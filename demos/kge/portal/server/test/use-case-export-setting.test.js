// Issue #759: PORTAL_USE_CASE_EXPORT hides Export as ODCS on the homepage's Browse by use case cards. It defaults to on,
// accepts only on or off, stops the portal at start naming itself for any other value, reaches the page through
// /api/config, and is documented with its values and default where the portal's settings are.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createApp } from "../src/app.js";
import { appSettings } from "../src/apps.js";
import { openSqliteRepository } from "../src/repository/sqlite.js";

const NAME = "PORTAL_USE_CASE_EXPORT";

function servedConfig(env, context) {
  const repository = openSqliteRepository({ PORTAL_SQLITE_PATH: ":memory:" });
  context.after(() => repository.close());
  const { app } = createApp({ repository, kge: {}, env, catalogueSync: false, uiPath: "not-present" });
  const route = app.router.stack.find((layer) => layer.route?.path === "/api/config").route;
  let body;
  route.stack[0].handle({}, { json(value) { body = value; } });
  return body;
}

test("PORTAL_USE_CASE_EXPORT defaults to on and accepts on or off (req. 1, 3)", () => {
  assert.equal(appSettings({}).useCaseExport, true);
  assert.equal(appSettings({ [NAME]: "on" }).useCaseExport, true);
  assert.equal(appSettings({ [NAME]: "off" }).useCaseExport, false);
});

test("an invalid PORTAL_USE_CASE_EXPORT stops startup and names the setting (req. 6)", () => {
  for (const value of ["", "OFF", "On", "false", "true", "no", "0", " off"]) {
    assert.throws(() => appSettings({ [NAME]: value }), /^Error: PORTAL_USE_CASE_EXPORT must be on or off$/, JSON.stringify(value));
    assert.throws(() => createApp({ env: { [NAME]: value, PORTAL_BACKEND: "sqlite", PORTAL_SQLITE_PATH: ":memory:" }, catalogueSync: false, uiPath: "not-present" }), /PORTAL_USE_CASE_EXPORT must be on or off/, JSON.stringify(value));
  }
});

test("PORTAL_USE_CASE_EXPORT reaches the page through /api/config, with its default (req. 1, 3)", (context) => {
  for (const [env, shown] of [[{}, true], [{ [NAME]: "on" }, true], [{ [NAME]: "off" }, false]]) {
    assert.equal(servedConfig(env, context).useCaseExport, shown, JSON.stringify(env));
  }
});

test("PORTAL_USE_CASE_EXPORT changes no other setting (req. 4)", (context) => {
  const { useCaseExport: on, ...others } = appSettings({});
  const { useCaseExport: off, ...othersOff } = appSettings({ [NAME]: "off" });
  assert.deepEqual([on, off], [true, false]);
  assert.deepEqual(othersOff, others);
  const { useCaseExport: servedOn, ...served } = servedConfig({}, context);
  const { useCaseExport: servedOff, ...servedOthers } = servedConfig({ [NAME]: "off" }, context);
  assert.deepEqual([servedOn, servedOff], [true, false]);
  assert.deepEqual(servedOthers, served);
});

test("PORTAL_USE_CASE_EXPORT is documented with its values and default in the settings reference, the example settings and the install guide (req. 5)", () => {
  const demo = new URL("../../../", import.meta.url);
  const read = (path) => readFileSync(new URL(path, demo), "utf8");
  for (const path of ["README.md", "kit/INSTALL.md"]) {
    const row = read(path).split("\n").find((line) => line.startsWith(`| \`${NAME}\` |`));
    assert.ok(row, `${path} has a row for ${NAME}`);
    const cells = row.split(" | ");
    assert.equal(cells[1], "`on`", `${path}: Compose's default`);
    assert.equal(cells[2], "`portal_use_case_export`, default `on`", `${path}: Terraform's variable and default`);
    assert.match(cells[3], /shows \(`on`\) or hides \(`off`\) \*\*Export as ODCS\*\* on its \*\*Browse by use case\*\* cards/, path);
    assert.match(cells[3], /any other value stops the portal at start, naming the setting/, path);
  }
  for (const path of [".env.example", "kit/compose/.env.example"]) {
    const lines = read(path).split("\n");
    const at = lines.indexOf(`${NAME}=on`);
    assert.ok(at > 0, `${path} sets ${NAME}=on`);
    assert.match(lines[at - 1], /^# Export as ODCS on the use case cards of Discover's homepage .*on or off, default on\..*stops the portal at start, naming the setting/, path);
  }
});
