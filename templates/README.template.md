# 🧠 Neurotech Jobs

A self-updating list of internships, new grad roles, and research positions in **brain-computer interfaces, neuromodulation, and neurotechnology**. Software, ML, hardware, neuroscience, and clinical roles, all in one place.

**{{COUNT}} open roles across {{COMPANIES}} companies** · updated {{UPDATED}}

<sub>{{TRACKS}}</sub>

Jobs are pulled every day straight from company career pages, so closed roles disappear on their own. All active relevant postings are shown, including older and undated roles. A blank age means the original posting date is unknown. Anything the bot misses (lab positions, postdocs, smaller startups) comes from the community.

> 🙌 **Know of a role or a company we're missing?** [Submit a job](../../issues/new?template=new_job.yml) or [suggest a company](../../issues/new?template=new_company.yml). It takes 30 seconds, and a bot turns it into a PR.

## Contents

{{TOC}}

### Legend

| | |
| --- | --- |
| 🔥 | Posted or first discovered in the last 7 days |
| 🛂 | Does not offer visa sponsorship |
| 🇺🇸 | Requires U.S. citizenship or clearance |
| 🏠 | Remote |
| 🎓 | PhD required |
| 🔒 | Recently closed |

Tags are detected automatically from the posting, so double-check them on the job page.

{{TABLES}}
{{RESEARCH}}

---

## How this works

A [GitHub Action](.github/workflows/update.yml) runs daily. It reads each company's public job board or careers page, tags each role by track and level, and rewrites this file. The raw data lives in [`data/jobs.json`](data/jobs.json); the static job board uses [`data/opportunities.json`](data/opportunities.json). Curated recurring summer programs are tracked separately in [`data/summer_programs.yaml`](data/summer_programs.yaml), with cycle-specific deadlines and review dates. NSF awards and research directories are automatically refreshed weekly; curated program pages are monitored daily. The entire pipeline uses public sources and deterministic parsing, with no paid API or LLM.

Want to help? See [CONTRIBUTING.md](CONTRIBUTING.md).
