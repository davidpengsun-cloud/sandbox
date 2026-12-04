# Installation playbook

Start with [INSTALL.md](INSTALL.md) to install or upgrade the system. The kit’s installation playbook at `guides/operator.md` covers the operator’s work and is the only playbook shipped with the kit. Keep `scripts/playbook.py` beside `scripts/kge` to run it with `kge playbook operator`; read the complete guide first.

For work on the pages, open Context in the portal and choose Docs. The signed-in person sees the guides for their responsibilities and access, including connecting apps and AI agents. Dev team playbooks are maintained in the development repository and are not included in this kit.

## Improvement proposals

The improvement job proposes a change to the pack and holds it for people to review. No proposal releases itself. Each step below is a `kge` command against the service or an operator job, or the same action on Context's Onboard page, which Context's Docs describe.

A proposal is one of two kinds. A proposal of aliases or phrases changes `pack.yaml` alone. A proposal of a new question form (a shape) also adds a test set, `shapes_<shape>_v1`, whose tests each carry a drafted reference SQL, and drafted worked examples in `pack.yaml`: these are drafts until a person approves them.

| Step | Who | Command | What it leaves |
|---|---|---|---|
| 1. Run the job | Knowledge engineer | `kge improve UNIT=<unit>`, then `kge wait` | A kept proposal, `open`, with its candidate pack, its question sets and its record in the store. A run that keeps no candidate leaves no proposal: see below |
| 2. Read it | Any reviewer | `kge review` | Nothing changed. It shows the proposal's id, items and states and, for a new question form, its drafts still waiting for approval |
| 3. Accept | Business team, or a steward | `kge accept PROPOSAL=open`, or `kge accept PROPOSAL=open ITEMS=<item id>` for one item | The items accepted. The pack is unchanged |
| 4. Approve, for a new question form only | Business team, or a steward | `kge approve PROPOSAL=open PRINCIPAL=<person>`, or with `ITEMS=<id>,<id>` for some drafts | Each draft approved, with the person and the date. The candidate is compiled again and its new hash recorded, so it is checked again as approved. The pack is unchanged |
| 5. Certify | A steward who did not accept the item | `kge certify PROPOSAL=open` | The items certified. For aliases or phrases, the pack's `pack.yaml` is replaced at once. For a new question form the pack is still unchanged, and certification is refused while any draft waits |
| 6. Check | Knowledge engineer | `kge checks` | The candidate checked. For a new question form, once the checks pass, the new test set is installed in the pack's fixture, or in the estate for a pack without one, together with the `pack.yaml` that declares it: both or neither. A failed write restores both, including the absence of a file that did not exist before. For aliases or phrases no test set is installed |
| 7. Sign off and release | Steward, then knowledge engineer | `kge sign-off`, then `kge publish` | The candidate released, and the proposal removed from the store |

A steward may accept an item, but never certify an item they accepted.

### While a proposal is held

The candidate's checks report the proposal held (V05) until every item is accepted and certified and, for a new question form, every drafted reference SQL and worked example is approved. Until then a new question form stays at `specify` (V07), and release refuses the candidate. A new question form advances only with every test passed and no wrong figure. A proposal's tests never come from held-out questions. Nothing in a proposal of aliases or phrases reaches the pack before certification, and nothing in a proposal of a new question form reaches the pack or its question sets before its checks pass.

While a proposal awaits review, a new improvement run is refused: finish or reject the open proposal first.

### Rejecting a proposal

The business team or a steward may reject a proposal whole at any point before it is certified, before or after accepting or approving any of it, instead of finishing steps 3 to 7. Rejection records the reviewer and any reason in each item's unit history, marks the proposal rejected, names its candidate in the store's `proposals/_rejected/`, so that candidate fails its checks (V05) and is never signed off or released, and removes the proposal's folder, candidate pack, question sets and record from the store. The pack and its question sets are unchanged, and the next improvement run is not held. A rejected proposal cannot be approved, certified, signed off or released. A certified proposal cannot be rejected, since its pack is installed at certification or at the next checks: roll the pack back instead.

Reject with `kge reject PROPOSAL=open PRINCIPAL=<person>`, adding `WHY=<reason>` to record a reason: an operator job that works whatever the settings say. On the page, rejection is offered only with `ONBOARD_REJECT=on`, as `POST /onboard/reject` and Curate's **Reject proposal**, which also needs `PORTAL_CEREBRO_CURATE_WRITES=on`. The setting is `off` by default: the route then answers as absent (404) and Curate shows no **Reject proposal**. The same setting offers approval on the page, as `POST /onboard/approve` and Curate's **Approve drafts**; `kge approve` works whatever it says.

A run that keeps no candidate removes its own proposal the same way: it marks the proposal rejected, names its candidate, where it built one, in `proposals/_rejected/`, and removes its folder, candidate pack, question sets and record, leaving nothing of it in the store. The candidate check's own cleanup removes only its temporary graph and chunks, never a proposal's review files.
