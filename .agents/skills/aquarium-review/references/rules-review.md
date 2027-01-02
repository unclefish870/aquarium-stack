# Review (REV)

How work is checked independently, when "done" may be said, how reports are ordered, and how feedback on the Aquarium
rules reaches the template. Load this file at every milestone check and in the closing milestone.

Each rule has the form **Rule**, **Why**, **Rejected alternatives**, **Applies when**; a rule without **Applies when** always applies (PRI-10).

---

## REV-01 Independent rule review and acceptance review in a fresh context

**Rule.** Work is reviewed in two independent reviews, at the frequency agreed in the working agreement (AUT-04;
recommended per milestone) and always over the whole project in the closing milestone (FIN-11):

- **Rule review:** are the skill rules, `AGENTS.md` and the canonical patterns (ARC-08) followed?
- **Acceptance review:** is every acceptance criterion ID implemented and tested?

Both run in a fresh context (REV-02). The results go into `records/reviews/`; every finding is fixed or justified in
the milestone report.

**Why.** The agent that wrote the code shares its own blind spots. A fresh context reads the code as the next
maintainer will.

**Rejected alternatives.** "The gates are the review": gates check what can be measured; patterns, fitness for purpose
and the meaning of documentation cannot be measured.

**Applies when.** Milestones as agreed; the closing milestone always.

---

## REV-02 Review method, model choice, model tiers and reasoning levels

**Rule.** Every required review (plan review PLN-21, milestone reviews REV-01, closing review FIN-11) runs in the most
independent way the tool offers and the user agreed to:

1. a dedicated reviewer subagent with its own fresh context, if the tool has subagents and the user agreed to use one;
2. otherwise a new session with the provided review prompt (`review-rules.md`, `review-acceptance.md`, `review-plan.md`
   in `.agents/skills/aquarium-main/assets/templates/`);
3. otherwise a structured self-review, explicitly marked as "not independent" in the report.

In user projects, the following four enhancements are **optional, but recommended**, and are agreed with the user
during planning in the working agreement (AUT-04). When the user declines a dedicated reviewer subagent, required
reviews still run via steps 2–3 above. When enabled, the agreed setup applies to plan reviews (PLN-21), milestone
reviews (REV-01) and the closing review (FIN-11), and the review record notes the reviewer's model and reasoning level:

- **Dedicated reviewer subagent:** using a fresh-context reviewer subagent at the agreed review frequency (recommended:
  yes, per milestone; separate from coding helpers under AUT-12, so allowed in single-agent mode too).
- **Reasoning levels:** avoid developing at a model's lowest reasoning level — use at least one level above the lowest,
  regardless of model (exceptions: a model without reasoning levels, or a situation where only the lowest level is
  technically usable). Run the reviewer at a **higher** reasoning level than the developer; if the developer already
  ran at its highest level, run the reviewer at its own highest available level. Compare levels coarsely across
  vendors, defaulting to the reviewer's highest available level in doubt; if the reviewer model offers only one
  reasoning level (or none higher than the developer's), use its highest available level — never choosing a lower level
  than the developer when a higher one exists.
- **Dynamic model tiers and model choice (precedence):** classify models coarsely into generic capability tiers by
  current general ratings, across vendors. Satisfy the target capability tier first, and within that tier prefer
  **another vendor** than the developing model, then **another model of the same vendor**; only if no model in the
  target tier is available, fall back along the same chain (another vendor → another model of the same vendor → the
  same model in a fresh context, otherwise steps 2–3 above):
  - *Frontier (top) tier:* never chosen automatically by the agent as a reviewer (only if the user explicitly names
    it). When a frontier-tier model develops, it counts above the upper tier, so a *mid (balanced) tier* reviewer
    suffices. If a frontier-tier model develops and no other model at all is available, ask the user whether to approve
    a fresh-context review on that same model or fall back to steps 2–3.
  - *Upper (flagship) tier:* when an upper-tier model develops, the reviewer may be one tier lower (*mid/balanced
    tier*) or in the upper tier, cross-vendor or same-vendor.
  - *Mid (balanced) tier or below:* when a mid-tier (or lower-tier) model develops, the reviewer should be at least one
    tier higher, up to the *upper (flagship) tier* (cross-vendor or same-vendor), never automatically a frontier-tier
    model.
- **Orchestrator (main agent) and developer subagents (AUT-12):** when the user chose multi-agent mode and the main
  agent acts as an orchestrator delegating coding to helper subagents, both the model-tier rule and the reasoning-level
  rule for the reviewer use the **orchestrator's** model and reasoning level as the reference (not the subagents'). The
  orchestrator itself still follows the lowest-reasoning recommendation, while developer subagents under it are exempt
  and may run at the lowest reasoning level even when higher levels are available.

**Why.** Tools, budgets and available models differ across users. Keeping the review itself mandatory while making the
dedicated reviewer subagent, cross-vendor model choice, capability tiers and reasoning levels optional preserves
quality guarantees without forcing extra subscriptions or automatic top-tier costs on users who do not want them.

**Rejected alternatives.** "Always a self-review": the weakest form for every tool. "Make reviews themselves optional":
contradicts REV-01, PLN-21 and FIN-11. "Require a second vendor and fixed model names": many users only have one
provider, and concrete model names go stale quickly; generic capability tiers with an explicit fallback stay valid
across generations. "Use a frontier-tier model automatically for every review": disproportionate cost for routine
reviews.

**Applies when.** Every review (PLN-21, REV-01, FIN-11) and the working agreement in planning (AUT-04).

---

## REV-03 "Done" only with green gates; name what was not run

**Rule.** The agent reports "done" only with green gates at the agreed level. Whatever it could not run (an
architecture it could not build, a test that needs a device it does not have) it names explicitly. There is no
"tested" without a test run.

**Why.** A done message is a claim the user acts on. A claim that hides what was not checked is worse than an honest
gap.

**Rejected alternatives.** "Report done when the code looks right": looking right is not evidence.

**Applies when.** Every done message: steps, milestones, the program.

---

## REV-04 Final report order

**Rule.** The final report (and, in short form, every milestone report) follows this order:

1. Deviation log (AUT-11); "none" if empty.
2. Acceptance criteria not met.
3. What was not run or checked (REV-03).
4. Questions collected in autonomous mode (AUT-10).
5. Results: milestones, acceptance criteria met, gate results.
6. Decisions the agent made itself (AUT-03).
7. Open suggestions (PLN-13).
8. Next steps.

The templates for it are `milestone-report.md` and `final-report.md` in
`.agents/skills/aquarium-main/assets/templates/`.

**Why.** The user reads the top of a report most carefully. Putting what went differently than agreed first makes sure
it is seen.

**Rejected alternatives.** "Lead with the achievements": a report that leads with success buries the parts that need
the user's decision.

**Applies when.** Milestone reports and final reports.

---

## REV-05 Standards feedback: collect, show, send only with consent

**Rule.** The agent never changes the Aquarium rule files (PRI-06). When something goes wrong architecturally, it does
not correct it silently: it names its reasoning and, if a project-specific rule was missing, adds it to `AGENTS.md`,
section "Project rules", in the rule form (PRI-10). Gaps in the Aquarium rules — and any bug, gap, or security-relevant
finding discovered in Aquarium itself (Aquarium Core, scripts, or template files) that is not specific to the project —
are never dropped: they are always collected in `records/standards-feedback.md` so they are reported to Aquarium as an
issue.

During the work the agent only collects; it does not ask. After the done message (for the first finished program and
after every later completed extension) it shows what it has collected and asks whether it should be sent. The user can
add their own remarks. The text:

- contains no project code, data, names or paths,
- is shown to the user in full before sending,
- is sent as an issue to the template repository `unclefish870/aquarium-stack`, matching the fields
  of its issue form, with `gh issue create` or a prefilled link to the form, only with the user's consent.

An issue about an update, a bug in Aquarium itself that cannot wait, or a security-relevant finding (REL-02) follows
the same rules on project details, showing and consent, but the agent raises it at once, not after the done message,
and names the package, both versions and what broke where applicable. The title of one about a known public security
gap begins with `Security:` and follows the issue form "Known security gap" (`security-fix.yml`), so that Aquarium
takes it up before everything else. A security-critical finding whose attack details must not be public yet is reported
privately via GitHub Security Advisories (`SECURITY.md` in the template repository), or worded strictly neutrally in
any public issue without describing the attack path.

A standing go of the user for such reports (GIT-10) replaces the question and the showing within its scope: the agent
sends each report when it is ready, cleaned as above, and notes its link in `records/standards-feedback.md`.

**Why.** Only the template owner changes the rules, but the rules improve through what projects learn. Collecting
quietly keeps the work flowing; asking at the end keeps the user in control of what leaves their machine.

**Rejected alternatives.** "Ask about feedback whenever a gap appears": it interrupts the work for something that can
wait. "Send feedback automatically": it could leak project details without the user's knowledge. "Let agents fix the
rules in the project": see PRI-06.

**Applies when.** Whenever a rule gap is noticed (collect); after every done message (ask).
