# Contributing

Thanks for helping keep this list useful.

## Add a job

Use the [Submit a job](../../issues/new?template=new_job.yml) form. A bot checks it and opens a pull request, and the job goes live once a maintainer merges it.

This is the best way to add roles the bot can't see, like lab positions, postdocs, RA roles, and companies with custom career sites.

## Add a company

Use the [Suggest a company](../../issues/new?template=new_company.yml) form. If the careers page is on Greenhouse, Lever, Ashby, Workable, Rippling, Personio, BambooHR, JazzHR, Polymer, or Recruitee, paste a link to that job board and the bot will track every opening automatically from then on.

To find the job board, click "Apply" on any of the company's postings and look at the URL:

| URL looks like | ATS |
| --- | --- |
| `job-boards.greenhouse.io/acme` | Greenhouse |
| `jobs.lever.co/acme` | Lever |
| `jobs.ashbyhq.com/acme` | Ashby |
| `apply.workable.com/acme` | Workable |
| `ats.rippling.com/acme` | Rippling |
| `acme.jobs.personio.com` | Personio |
| `acme.bamboohr.com/careers` | BambooHR |
| `acme.applytojob.com` | JazzHR |
| `jobs.polymer.co/acme` | Polymer |
| `acme.recruitee.com` | Recruitee |

Confirmed jobs stay listed regardless of age. The 60-day threshold is for reporting. If a source fails, listings last seen more than seven days ago stay in the archive until verified again. An empty feed or a drop of at least half from five or more roles needs a matching result on a later day before missing jobs close.

## Report a problem

Wrong tag, dead link, or a role that doesn't belong here? Open a regular issue.

## Maintainer setup (one time)

1. **Settings → Actions → General → Workflow permissions**: choose "Read and write permissions" and check "Allow GitHub Actions to create and approve pull requests".
2. Create the labels the issue forms use:
   ```bash
   gh label create new-job --color 0E8A16
   gh label create new-company --color 1D76DB
   gh label create submission --color FBCA04
   ```
3. No API key or paid service is required; unmatched roles remain visible under Other.
4. Run **Actions → Update job list → Run workflow** once, then `python -m ntj check` locally to find any company slugs that need fixing.

## Working on the code

```bash
pip install -r requirements.txt pytest
python -m pytest                      # run tests
PYTHONPATH=src python -m ntj check    # test every company's job board
PYTHONPATH=src python -m ntj update   # full update, rewrites README.md
PYTHONPATH=src python -m ntj reu      # search NSF now for neuro REU sites
PYTHONPATH=src python -m ntj detect "Company Name" --careers-url https://...
```

Layout:

| Path | What it does |
| --- | --- |
| `companies.yaml` | Companies the bot tracks |
| `data/manual_jobs.yaml` | Jobs added by hand or from issues |
| `data/jobs.json` | Generated state: every open and recently closed job |
| `src/ntj/fetchers.py` | One fetcher per ATS |
| `src/ntj/classify.py` | Rule-based track, level and flag tagging |
| `src/ntj/programs.py` | Research directories and program-page monitoring |
| `src/ntj/state.py` | Tracks first seen / closed dates across runs |
| `src/ntj/render.py` | Builds README.md and EXPERIENCED.md |
| `src/ntj/reu.py` | Weekly search for neuro-related NSF REU sites, builds NSF_REU.md |
| `data/nsf_reu_overrides.yaml` | Hand fixes for the NSF page: exclusions, shorter names, program links |
| `data/summer_programs.yaml` | Hand-kept summer research programs shown in the README; an `nsf_award: <id>` also hides that NSF site from the auto list |
| `src/ntj/issues.py` | Turns issue-form submissions into data changes |

If a role gets the wrong track or level, the fix usually goes in the rules in `classify.py`. Add a test case in `tests/test_classify.py` along with the change.


## Summer research programs

Add recurring programs (whether NSF-funded or not) to `data/summer_programs.yaml`.
Use a permanent official program page, the host and location, and research focus.
Only set `cycle`, `opens`, and `deadline` when the official page or application
portal confirms them. Use `verified_on` for the date you reviewed the source.
Never advance last year's deadline automatically; leave uncertain dates blank.
Set `nsf_award` if the same program is already in the NSF feed.
Add new multi-institution discovery directories under `directories`.

Run `PYTHONPATH=src python -m ntj programs --refresh` to force program-page
and directory checks, or `python -m ntj programs --check-links` to audit links
and outdated verification dates. The existing daily updater checks curated
pages daily and supported directories weekly. Results are cached in
`data/program_monitor.json`; explicit date labels and visible content/link
hashes detect changes. Failed checks keep earlier results.

The Amgen adapter lists explicitly dated host rows as broader biomedical
opportunities, not verified neuroscience placements. Known SRTP/SSRP overlaps
are suppressed. Leadership Alliance links matching research/neuroscience terms
and ambiguous dates appear in the review queue (CLI and CI step summary) rather
than being automatically promoted to active programs. Review official pages
before inserting new or updated curated dates. No paid API or LLM is involved.

## Static job board

The dependency-free frontend lives in `docs/index.html`, and the renderer
writes its data feed to `data/opportunities.json` from the same job state and
research registry used by the README. Preview locally:

```sh
PYTHONPATH=src python -m ntj render
python -m http.server 8000
```

Open http://localhost:8000/docs/ to preview.

For GitHub Pages, choose **Deploy from a branch**, then `main` and `/docs`
in repository Settings → Pages. The daily update workflow commits the feed;
the site reads that feed from the public repository.
