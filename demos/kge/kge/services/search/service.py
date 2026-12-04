"""Deterministic discovery using certified term mappings, lineage and governed retrieval."""
from __future__ import annotations

import re

from kge.pipeline.settings import search_passage_min_similarity
from kge.services import catalogue, identity
from kge.services.ask import Engine
from kge.semantics.readingrules import column_label, filter_phrases
from kge.services.search.models import DEFAULT_KINDS, Hit, Search, SearchResponse, Why


FAMILY_MEMBER = .9
"""A family member found through its family's head: this share of the head's score."""


def words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def contains(text: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "


def passage_text(text: str, query: str, width: int = 240) -> str:
    """Show the matching phrase or token, or the opening of a semantic-only match."""
    tokens = re.findall(r"[^\W_]+", query)
    patterns = [r"[\W_]+".join(map(re.escape, tokens)), *map(re.escape, tokens)]
    matches = [match for pattern in patterns if pattern
               if (match := re.search(r"\b" + pattern + r"\b", text, re.IGNORECASE))]
    start = max(0, matches[0].start() - 60) if matches else 0
    return ("…" if start else "") + text[start:start + width] + ("…" if start + width < len(text) else "")


def search(engine: Engine, who: str, request: Search, products: list[str] | None = None, engineer: bool = False) -> SearchResponse:
    """Highest evidence wins per kind/unit/id; ties sort by kind, unit and id.

    Exact terms score 1, synonyms .95, partial phrases .9, metadata .8,
    one lineage hop .6 of its source, and positive passages at most .7.
    With no full product match, multi-word metadata falls back to token
    coverage weighted by name (1), description (.9) and other fields (.8),
    at less than .7, without propagating partial evidence through lineage.
    Terms shared across units appear once per readable unit. Documents must
    belong to a readable unit, even when retrieval permits unscoped documents.
    A filter phrase (kind filter) is returned only when kinds names it: each
    phrase the pack declares for a value of a readable, unrestricted column, with
    its business label and value, and its physical column for an engineer alone.
    A term that only heads a declared term family (it has no figure of its own,
    Engine.FAMILY_NOUNS) is a term hit in each unit that holds a member the
    caller may read, and those members are term hits beside it, at .9 of its
    score, each naming the head it came through (why.via).
    """
    units = identity.readable_units(engine, who)
    scoped = None if products is None else {p.casefold() for p in products}
    if scoped is not None:
        units = [unit for unit in units if any(p.startswith(unit.casefold() + ".") for p in scoped)]
    if not units or request.kinds == []:
        return SearchResponse(hits=[])
    g = engine.g
    domain = g.domain()
    restricted = {".".join(column) for column in domain["restricted"]}
    query = words(request.query)
    if not query:
        return SearchResponse(hits=[])
    kinds = set(request.kinds or DEFAULT_KINDS)
    hits: dict[tuple[str, str, str], Hit] = {}

    def add(kind, unit, identifier, title, score, why, **extra):
        if unit not in units:
            return
        hit = Hit(kind=kind, unit=unit, id=identifier, title=title, score=round(score, 6), why=why,
                  restricted=kind == "column" and identifier in restricted, **extra)
        key = kind, unit, identifier
        old = hits.get(key)
        if old is None or (-hit.score, hit.why.kind != "name", hit.why.model_dump_json()) < (-old.score, old.why.kind != "name", old.why.model_dump_json()):
            hits[key] = hit

    tables = {row["id"]: row for row in g.q(
        "MATCH (t:Tbl) WHERE t.unit IN $units RETURN t.id AS id, t.unit AS unit, t.name AS title ORDER BY t.id",
        {"units": units})}
    columns = g.q(
        "MATCH (t:Tbl)-[:HAS_COLUMN]->(c:Col) WHERE t.unit IN $units AND c.unit IN $units "
        "RETURN c.id AS id, c.unit AS unit, c.name AS title, c.description AS description, t.id AS product ORDER BY c.id",
        {"units": units})
    if scoped is not None:
        tables = {identifier: row for identifier, row in tables.items() if identifier.casefold() in scoped}
        columns = [row for row in columns if row["product"].casefold() in scoped]
    for row in [*tables.values(), *columns]:
        for reason, text in (("name", row["title"]), ("description", row.get("description") or "")):
            if contains(words(text), query):
                add("column" if "product" in row else "product", row["unit"], row["id"], row["title"], .8,
                    Why(kind=reason, text=text))

    tokens = set(query.split())
    partials = []
    if len(tokens) > 1:
        metadata = {p.id: p for p in catalogue.get(engine.profile, units).products
                    if p.id in tables and not getattr(p, "portal_only", False)}
        children: dict[str, list[dict]] = {}
        for row in columns:
            children.setdefault(row["product"], []).append(row)

        def matching_text(fields):
            return " · ".join(text for text in fields if tokens & set(words(text).split()))

        for identifier, row in tables.items():
            product = metadata.get(identifier)
            context = [row["unit"], domain.get("labels", {}).get(row["unit"], ""), row["title"]]
            if product:
                context.extend([product.name, product.description, product.domain])
            fields = [text for c in children.get(identifier, []) for text in (c["title"], c.get("description") or "")]
            text = matching_text([*context, *fields])
            weighted = [(value, .8) for value in [*context, *fields]]
            weighted.append((row["title"], 1))
            if product:
                weighted.extend([(product.name, 1), (product.description, .9)])
            coverage = [max((weight for value, weight in weighted if token in words(value).split()), default=0)
                        for token in tokens]
            if any(coverage):
                partials.append((row, (.6 * sum(weight > 0 for weight in coverage) + .1 * sum(coverage)) / len(tokens), text))
            if tokens <= set(words(text).split()):
                add("product", row["unit"], identifier, row["title"], .8, Why(kind="description", text=text))
            for column in children.get(identifier, []):
                own = [column["title"], column.get("description") or ""]
                text = matching_text([*context, *own])
                if tokens & set(words(" ".join(own)).split()) and tokens <= set(words(text).split()):
                    add("column", column["unit"], column["id"], column["title"], .8,
                        Why(kind="description", text=text))

    terms = g.q("MATCH (t:Term) RETURN t.id AS id, t.name AS name ORDER BY t.name")
    aliases = domain["aliases"]
    identifiers = {term["name"]: term["id"] or term["name"] for term in terms}

    def term_hits(name, identifier, title, score, why, own=True):
        """The hits a term's evidence gives in each unit that holds one of name's figures the caller may read: a term
        hit for identifier and title and, where own, the column, product and metric hits of name itself."""
        for column in g.implementations(name):
            unit = column["unit"]
            if unit not in units:
                continue
            product = f"{unit}.{column['tbl']}"
            if scoped is not None and product.casefold() not in scoped:
                continue
            add("term", unit, identifier, title, score, why)
            if own:
                add("column", unit, f"{product}.{column['col']}", column["col"], score, why)
                if product in tables:
                    add("product", unit, product, tables[product]["title"], score,
                        why.model_copy(update={"via": [f"{product}.{column['col']}"]}))
        measures = g.q(
            "MATCH (m:Measure)-[:MEASURE_OF]->(t:Term {name: $term}), (m)-[:COMPUTED_FROM]->(c:Col) "
            "RETURN m.id AS id, c.unit AS unit, c.id AS col ORDER BY m.id, c.id", {"term": name})
        grouped: dict[str, list[dict]] = {}
        for row in measures:
            grouped.setdefault(row["id"], []).append(row)
        for measure, sources in grouped.items():
            if any(row["unit"] not in units or (scoped is not None and row["col"].rsplit(".", 1)[0].casefold() not in scoped) for row in sources):
                continue
            for unit in sorted({row["unit"] for row in sources}):
                if own:
                    add("metric", unit, measure, name, score, why)
                add("term", unit, identifier, title, score, why)
        for context in engine.semantics.contexts_of(name):
            required = {context.unit, *(table.split(".", 1)[0] for join in context.joins
                                       for table in (join.source, join.target)),
                        *(rule.table.split(".", 1)[0] for rule in (*context.filters, *context.selectors))}
            required_tables = {context.fact, *(table for join in context.joins for table in (join.source, join.target)),
                               *(rule.table for rule in (*context.filters, *context.selectors))}
            if not required <= set(units) or (scoped is not None and not {t.casefold() for t in required_tables} <= scoped):
                continue
            add("term", context.unit, identifier, title, score, why)
            if own:
                add("metric", context.unit, context.measure, name, score, why)
                if context.fact in tables:
                    add("product", context.unit, context.fact, tables[context.fact]["title"], score,
                        why.model_copy(update={"via": [context.id]}))

    heads = getattr(engine, "FAMILY_NOUNS", None) or {}
    members = g.member_terms() if hasattr(g, "member_terms") else None
    available_columns = {row["id"]: row["unit"] for row in columns if row["id"] not in restricted}
    for term in terms:
        name = term["name"]
        evidence = []
        for phrase in sorted({name, *(phrase for phrase, target in aliases.items() if target == name)}):
            normalized = words(phrase)
            if contains(query, normalized) or contains(normalized, query):
                synonym = normalized != words(name)
                score = (.95 if synonym else 1.0) if query == normalized else .9
                evidence.append((score, phrase, synonym))
        if not evidence:
            continue
        score, phrase, synonym = sorted(evidence, key=lambda item: (-item[0], item[2], item[1]))[0]
        why = Why(kind="synonym" if synonym else "term", text=phrase, term=name)
        if members is not None and name in members.names:
            for column in members.columns(name):
                if column in available_columns:
                    add("term", available_columns[column], identifiers[name], name, score, why)
            continue
        term_hits(name, identifiers[name], name, score, why)
        for member in heads.get(name, {}).get("members", ()):
            term_hits(member, identifiers[name], name, score, why, own=False)
            term_hits(member, identifiers.get(member, member), member, score * FAMILY_MEMBER,
                      why.model_copy(update={"via": [identifiers[name]]}), own=False)

    direct = dict(hits)
    for link in g.q(
        "MATCH (a:Tbl)-[:DERIVED_FROM]->(b:Tbl) WHERE a.unit IN $units AND b.unit IN $units "
        "RETURN a.id AS derived, b.id AS source ORDER BY a.id, b.id", {"units": units}):
        for source, target in ((link["source"], link["derived"]), (link["derived"], link["source"])):
            if source not in tables or target not in tables:
                continue
            origin = direct.get(("product", tables[source]["unit"], source))
            if origin:
                row = tables[target]
                add("product", row["unit"], target, row["title"], origin.score * .6,
                    origin.why.model_copy(update={"via": [*origin.why.via, source]}))

    if not any(hit.kind == "product" for hit in hits.values()):
        for row, score, text in partials:
            add("product", row["unit"], row["id"], row["title"], score, Why(kind="description", text=text))

    if "filter" in kinds:
        business = domain.get("business") or {}
        descriptions = g.column_descriptions()
        for row in readable_filters(filter_phrases(request.query, declared_filters(domain)), restricted, units, scoped):
            column = row["column"]
            add("filter", column.split(".", 1)[0], row["id"], row["phrase"], row["score"], Why(kind="phrase", text=row["phrase"]),
                label=column_label(column, business, descriptions), **({"value": row["value"]} if row["value"] is not None else {}),
                **({"column": column} if engineer else {}))

    if "document" in kinds and scoped is None:
        for document in g.document_metadata():
            metadata = "; ".join(f"{key}: {document[key]}" for key in ("id", "unit", "kind", "owner", "version", "published_at", "shelf")
                                 if document.get(key))
            if contains(words(document["title"] or ""), query):
                add("document", document["unit"], document["id"], document["title"], .8,
                    Why(kind="name", text=document["title"]))
            if contains(words(metadata), query):
                add("document", document["unit"], document["id"], document["title"], .6,
                    Why(kind="description", text=metadata))
        passages = g.retrieve(request.query, who, "analysis", k=100)["exact"]
        documents = g.certification([row["doc"] for row in passages])
        floor = search_passage_min_similarity()
        passages = [row for row in passages if row["doc"] in documents
                    and documents[row["doc"]]["unit"] in units and row["score"] > 0 and row["score"] >= floor]
        texts = {row["id"]: row["text"] for row in g.q(
            "MATCH (c:Chunk) WHERE c.id IN $ids RETURN c.id AS id, c.text AS text",
            {"ids": [row["chunk"] for row in passages]})} if passages else {}
        for row in passages:
            document = documents[row["doc"]]
            add("document", document["unit"], row["doc"], row["title"], min(row["score"], 1) * .7,
                Why(kind="passage", text=passage_text(texts.get(row["chunk"]) or row["excerpt"], request.query),
                    chunk=row["chunk"], similarity=row["score"]))
    ranked = sorted((hit for hit in hits.values() if hit.kind in kinds),
                    key=lambda hit: (-hit.score, hit.kind, hit.unit, hit.id))
    return SearchResponse.model_validate({"hits": [visible(hit) for hit in ranked[:request.limit]]})


FILTER_FIELDS = ("label", "value", "column")


def visible(hit: Hit) -> dict:
    """A hit as the response holds it: a filter phrase's own fields only where it has them, so no other hit changes."""
    return {key: value for key, value in hit.model_dump().items() if key not in FILTER_FIELDS or value is not None}


def readable_filters(rows: list[dict], restricted: set[str], units: list[str], scoped: set[str] | None) -> list[dict]:
    """The filter phrases a person may see: a column in a unit they may read, in the products a page scopes to, and
    never a restricted column's, whose values are personal data: neither the filtered column nor, for a code's declared
    name, the column the name comes from."""
    return [row for row in rows if row["column"] not in restricted and row.get("name_column") not in restricted
            and row["column"].split(".", 1)[0] in units
            and (scoped is None or row["column"].rsplit(".", 1)[0].casefold() in scoped)]


def declared_filters(domain: dict) -> list[dict]:
    """Every filter phrase the pack declares, each {id, phrase, column, value}: a predicate's phrases, and each code's
    declared name (a code and name pair's members, with the name's own column as name_column), read from the compiled
    domain."""
    rows = []
    for n, row in enumerate(domain.get("vocabulary") or (), 1):
        params = row["params"]
        if row["kind"] == "predicate" and params.get("column"):
            values = params.get("values")
            value = params.get("value") if params.get("value") is not None else (", ".join(map(str, values)) if values else None)
            for phrase in params.get("phrases") or ([params["phrase"]] if params.get("phrase") else []):
                rows.append({"id": f"filter:{n}:{'-'.join(words(phrase).split())}", "phrase": phrase, "column": params["column"],
                             "value": None if value is None else str(value)})
        elif row["kind"] == "code_name_pair" and params.get("code"):
            for member in params.get("members") or ():
                rows.append({"id": f"filter:{n}:{'-'.join(words(str(member['name'])).split())}", "phrase": str(member["name"]),
                             "column": params["code"], "value": str(member["code"]), "name_column": params.get("name")})
    return rows
