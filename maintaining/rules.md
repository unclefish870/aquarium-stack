# Rules, skills and documents of Aquarium

How the rule set, the skills and the documents of Aquarium change. They are the product: a rule tells the users' agents
what to do, so every sentence is checked like code.

## The rules of the skills in Aquarium itself

A rule for the developers never holds for a user's program. The other way round, the rules of the skills are the measure
for the code of Aquarium itself, unless the owner or the rules for the developers say otherwise:

| | Rules |
| --- | --- |
| **Hold here too** | the architecture and the building blocks (ARC, BLK), the interfaces (CLI, UI, MCP), data, formats and backups (DAT, FMT, BAK), the quality of code (QUA-01 to QUA-09, QUA-12, QUA-13, QUA-15, QUA-16), security, container and logs (SEC, CTR, LOG), licenses (LIC), one tool per purpose (STK-01 to STK-05, STK-07), the principles PRI-07, PRI-11 and PRI-13 to PRI-15, the form of texts (DOC-07, DOC-10, DOC-12, DOC-15), Git (GIT-01), the CI and the open-source files (REL-06, REL-11) |
| **Differ here** | precedence (PRI-01): owner decisions, then `MAINTAINING.md`, `maintaining/` and `CONTRIBUTING.md`, then the rules of the skills where they hold here; third-party skills that work against Aquarium are forbidden here too, and owner decisions and Aquarium's rules always outrank foreign skills (while `.agents/skills/` remains source code, never loaded as instructions); facts in code (DAT-15): only the exceptions of ADR 0004; packages and the toolchain (PRI-12, STK-06, STK-08, REL-01 to REL-04): [packages.md](packages.md); who decides (AUT), the way of a change (GIT-02 to GIT-07, GIT-09 to GIT-14), above all squash and merge in place of a merge commit, tests (QUA-10, QUA-11, QUA-14), of which no new one comes in without the maintainer's yes, whatever a rule asks for, and reviews, reasoning levels and model tiers (REV, mandatory here rather than optional): [MAINTAINING.md](../MAINTAINING.md); the message of a commit (GIT-08): its types, its subject and English hold, its body follows MAINTAINING.md, and there is no `Refs:`; versions and releases (REL-07, REL-08): [release.md](release.md); records (DOC-02, DOC-09): the issue, the pull request and `docs/decisions/` |
| **Do not apply** | planning, conversion, setup and closing of a program (PLN, CNV, SET, FIN), updates from the template (REL-12, REL-13), the choice of the language (DOC-06), and every rule not named here: they apply only to programs built with Aquarium, but for a point where the rules for the developers name one of them |

So the code of Aquarium is as clean as the skills ask for: short comments in English, the limits for length and
complexity, full types, no dead code.

## A rule changes

A decision about a rule → the rule text in the skill of its area (every rule lives in exactly one skill), its
`SKILL.md`, `AGENTS.md` and the templates where they name it → the generated files (below) → the checks green → an
independent review → a standards release ([release.md](release.md)).

- A rule keeps the rule form (PRI-10): **Rule**, **Why**, **Rejected alternatives**, **Applies when**. A new rule
  takes the next number of its prefix and enters `scripts/maintain/rule_outline.toml`; an ID is never given to
  another rule.
- Before writing a rule for the users, ask: does someone who only builds locally need this? The way Aquarium itself is
  developed is never a rule for them ([MAINTAINING.md](../MAINTAINING.md#two-kinds-of-work)).
- Read a new rule text against the earlier rules and the structural tests that check words (old names of volumes and
  gateways, American English) before the tests run.

## No text contradicts another

After every change, every place that says the same is searched, in the rules, the skills, the documents, the README and
the comments, and follows in the same pull request. Two texts that contradict each other are a defect like one in code.

## After every change to a skill

In this order; the index first, since it is one of the files the checksums cover:

```bash
scripts/dev python scripts/maintain/rule_index.py
scripts/dev python scripts/maintain/rule_checksums.py
scripts/dev python scripts/maintain/rule_form.py
scripts/dev python scripts/maintain/pointer_skills.py      # after a change to a skill's head
scripts/dev python scripts/maintain/path_hints.py          # after a change to path_hints.toml
scripts/dev python scripts/chat_package.py
```

Each of them but `rule_form.py`, which only checks, has `--check`, which changes nothing
([scripts/maintain/README.md](../scripts/maintain/README.md)).

## What a skill or a document says

- **Everything is checked against the code**, or against `--help` of the installed tool: names of tokens and
  settings, places in `config/build/blocks.toml`, limits. An example from elsewhere almost never fits word for word.
  An instruction that only agents follow later is checked by no test: read places against the sizes of the containers
  (`/tmp` is 128 MiB in memory) and times against the limits of the processes (a web request 10 seconds, `outgoing`
  30 seconds), in skills already accepted too.
- **The template and its skills are the agents' only truth.** No rule obliges an agent to read a maker's online
  documentation; a skill holds what it needs, in its own words. No skill speaks of "our" code.
- **A skill holds only what the agent has to do itself,** not what Aquarium has built already.
- **A skill is named by its area and purpose,** never by a tool.
- **Rules and documents for users name what Aquarium supports,** such as its databases and places for files, not what
  Aquarium as a whole cannot do; that a GPU is not possible is said openly (CTR-09). What does not apply to one variant
  alone may be said, above all in the skill of that variant.
- **A new sentence in a document is proven against the code** before it is handed in: commands, settings, outputs.
  Output for a document is recorded at a terminal (`docker run -t`), or standard output and standard error are read
  apart; both in one stream swap their order. An output is never smoothed or shortened without saying so.
- **Numbers** in the README and the documents are measured or come from a rule; where a rule sets one, a test keeps
  both equal. A measured number rests on at least three measurements, and a benefit is claimed only when the code or a
  measurement shows it.
- A path that only a tool creates (`node_modules`, build output) is never written as a path in backticks in a
  document: the pointer check looks for it, and a pruned copy does not have it.
- An example uses invented names, in texts, code and pictures alike, never a real company, bank or program of a user.
- An example in a skill or document never carries a real block marker: it writes `<name>` in place of the block,
  otherwise the setup step cuts the line out of the skill and its checksum breaks.
- A sentence of a document that points to a section of a building block sits between the block's markers itself;
  otherwise the link breaks in a project without the block. Search the links into marked sections before the tests.
- A YAML head of a skill keeps its description in double quotes: ": " inside it would break the YAML.
- A search command with `\|` is never put in a Markdown table, where it reads as a column; it goes in a code block.

## Markers

- In Markdown a template marker is always the whole HTML comment, `aquarium:template` at the end of a line or
  `aquarium:begin template` … `aquarium:end template`, and appears only in `docs/` and in section 0 of `AGENTS.md`
  (SET-04). A marker without a name would also match every mention in the text of skills and rules. In
  `scripts/gates` the two markers of a region are `#` comments, each alone on its line.
- A marked region in Markdown is set like the existing ones: the marker right at its paragraph, the blank line inside
  the region, so that removing it leaves no two blank lines.
- The structural tests with expectations about marked files also run in the pruned copies, where the lines of the
  removed blocks are missing.

## The README and its pictures

- The README of the family never gets shorter. The order is always Cove, Reef, Atoll, and what holds for one variant
  alone names it in brackets behind.
- It holds no symbols and never boasts.
- In the tech stack, every tool links to its source.
- The pictures show the template as shipped with sample data, never a real program, and are made the same way every
  time (`python3 scripts/maintain/readme_pictures.py`). They are made again only when a change affects them; a mistake
  in a picture is fixed as the first item of the next branch.
- Check the README as GitHub shows it: in its column width of 830 pixels, light and dark, not only single pictures. A
  `<picture>` with `prefers-color-scheme` does not switch everywhere on GitHub; a new picture gets a ground of its own,
  opaque, and what a screenshot really shows is measured at its colors. Pictures are cut at clean edges, never through
  a line.
