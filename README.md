# nFit: AIX & Linux on Power Right-Sizing Toolkit

<div align="center">

*A modern, data-driven toolkit for accurately right-sizing IBM Power Systems LPARs, to deliver statistically sound CPU entitlement recommendations.*

</div>

<p align="center">
  <img src="https://img.shields.io/badge/license-AGPL--3.0-blue.svg" alt="License: AGPL v3.0">
  <img src="https://img.shields.io/badge/author-Niël_Lambrechts-orange" alt="Author">
  <img src="https://img.shields.io/badge/platform-AIX_|_Linux_on_Power-lightgrey" alt="Platform">
  <img src="https://img.shields.io/badge/perl-v5.x-blue" alt="Perl Version">
  <img src="https://img.shields.io/badge/python-v3.x-blue" alt="Python Version">
</p>

---
## Overview

**nFit** is a sophisticated analysis suite designed to assist with AIX and Linux on Power LPAR CPU right-sizing. It leverages historical performance data from NMON (`PhysC` - Physical CPU consumed) and Run-Queue (`RunQ`) to provide data-driven, statistically sound entitlement recommendations. The suite moves beyond subjective "eye-balling" of performance graphs by offering a consistent, automatable, and deeply configurable approach to capacity planning.

At its core, nFit helps you optimise resource utilisation by ensuring critical workloads have the guaranteed CPU they need while identifying potential savings by accurately sizing less critical systems. With its single-pass engine, it can process vast NMON archives quickly, making it suitable for both ad-hoc analysis and large-scale, continuous capacity management.

To provide maximum flexibility, nFit can process this performance data from two distinct sources:

1. Direct NMON File Processing (Quick Start)

For users who want to analyse existing NMON files without a complex setup, nFit can directly process a directory full of standard .nmon files. This is the fastest way to get started and is ideal for ad-hoc analysis, proof-of-concept projects, or analysing data from systems that are not part of a centralised monitoring solution. The only prerequisite is having a collection of NMON data files.

2. Time-Series Database Integration (Enterprise Monitoring)

For continuous, long-term monitoring and analysis, nFit integrates seamlessly with a time-series database stack. This method is recommended for environments where performance data is centrally collected and stored. It typically involves using njmon to feed performance data into an InfluxDB database, which can then be visualised with Grafana.

For more information on setting up this stack, refer to [njmon Intro and Update](https://www.ibm.com/support/pages/njmon-intro-and-update). For a detailed installation guide, see [njmon + InfluxDB + Grafana Series 10: nimon Intro & Setup](https://www.youtube.com/watch?v=9_wG9H60AGg) by Nigel Griffiths.

## 🎬 nFit Smoothing Visualisation

The following example provides a basic animated visualisation of how nFit applies exponential moving average (EMA) smoothing and a final linear regression to a stream of NMON data. While not a comprehensive demonstration, it gives a clear sense of how the tool works in practice.

![nFit Smoothing Thumbnail](./examples/nfit-smoothing.gif)]

## 🚀 QuickStart (v10)

nFit v10 sizes the CPU entitlement and virtual processors (VPs) of every LPAR on a managed system from staged
performance data, and plans the estate as one **planning cycle**. What changed from v9, the behaviour changes on
upgrade and the known limitations are in the release notes of the
[GitHub release](https://github.com/niel-lambrechts/nfit/releases).

**1. Get the release**

Download `nfit-<version>-<commit>.tar.gz` from the GitHub release and unpack it. The release archive holds every
program, including `nfit-forecast`, which is kept in its own repository; `PACKAGE.txt` names the commits it was built
from. The GitHub "Source code" archive of this repository does **not** include `nfit-forecast`. From a source
checkout, place the `nfit-forecast` repository beside this one and link the program into this one:

```bash
cd nmon-fit && ln -s ../nfit-forecast/nfit-forecast nfit-forecast
```

```bash
tar -xzf nfit-<version>-<commit>.tar.gz
cd nfit-<version>
./nfit-profile --version
```

**2. Install the prerequisites**

| Component | Needs | Install |
|---|---|---|
| `nfit`, `nfit-profile`, `nfit-stage-nmon` | Perl 5 with the `JSON` and `List::MoreUtils` modules (`JSON::XS` recommended for speed); the other modules ship with Perl | `cpanm --installdeps .` (see `cpanfile`) |
| `nfit-stage-influxdb` | Python 3.9 or later; InfluxDB client packages | `pip install -r requirements-stager.txt` |
| `nfit-forecast` | **Python 3.12 or later** (its pinned numpy and scipy need it) | `pip install -r requirements-forecast.txt` (release archive; `requirements.txt` of the `nfit-forecast` repository in a source checkout) |
| `nfit-plot` | Python 3.9 or later; matplotlib, numpy | `pip install -r requirements.txt` |

A virtual environment is recommended for the forecasting component; `scripts/run-nfit-cycle-parallel` puts
`~/.venvs/nfit-forecast` first on the path when it exists:

```bash
python3.12 -m venv ~/.venvs/nfit-forecast && . ~/.venvs/nfit-forecast/bin/activate
pip install -r requirements-forecast.txt
```

**3. Configure**

| File | Purpose |
|---|---|
| `etc/nfit.profiles.cfg` | The sizing profiles (shipped) |
| `etc/nfit.vms.cfg` | Tiers, roles (VIOS, PowerHA), calendars and `[GLOBAL]` settings. Start from `etc/nfit.vms.cfg.sample`; set `timezone` in `[GLOBAL]` |
| `etc/nfit.seasonality.cfg` | Seasonal events. Start from `etc/nfit.seasonality.cfg.sample` |
| `etc/influxdb.conf` | InfluxDB access for the stager: a `[database]` section with `HOST`, `PORT`, `USER`, `PASSWORD`, `DATABASE` (and `VERSION = 1`). Holds credentials: keep it private |
| `--config <csv>` | The VM configuration inventory (see `examples/VM-configs.csv`) |

**4. Stage the data** (one directory per managed system under `stage/`)

```bash
# From InfluxDB (njmon): PhysC, PhysB and pool evidence, 90 days
./nfit-stage-influxdb --mgsys <serial> --days 90
# From NMON files
./nfit-stage-nmon --srcdir /archive/nmon --days 90
```

Pool evidence and PhysB come from InfluxDB/njmon data only; NMON-staged data is sized without them.

**5. Run a planning cycle**

```bash
scripts/run-nfit-cycle-parallel --stage stage --cycle cycles/2026-12 --config config-all.csv --verify-repeat
```

Each managed system is analysed into the cycle, then the cycle is finalised once, so that standbys, moved LPARs and
pools that span frames are resolved together. Read `cycles/2026-12/cycle-footprint.txt` first, then the CPU and Pool
Plan at the head of each system's rationale, then the CSV (under `cycles/2026-12/final/`).

Every LPAR has three figures:

| Figure | Meaning |
|---|---|
| **Current** | What is installed today |
| **Cycle** (Cycle EC / Cycle VP) | What to configure in this planning cycle, within the safe steps of one cycle, in the order the Action column states |
| **Target** (Target EC / Target VP) | The end state the evidence supports; reached over one or more cycles |

**6. History, seasonal analysis and forecasting**

```bash
scripts/run-nfit-cycle-parallel --stage stage --cycle cycles/2026-12 --config config-all.csv \
    --update-history --seasonal --forecast <EVENT>
./nfit-forecast --nmondir stage/<serial> --seasonal-event <EVENT> --tournament
```

`--update-history` keeps the monthly history beside the staged data (`history/<serial>`), `--seasonal` analyses the
events of `etc/nfit.seasonality.cfg`, and `--forecast` runs `nfit-forecast` for an event. The model tournament runs
only with `--tournament`.

A single managed system can be analysed on its own: `./nfit-profile --nmondir stage/<serial> --config config-all.csv
--decay-over-states`. Each program describes its options with `--help`.

**7. Upgrading from v9**

Read "Behaviour changes on upgrade" and "Upgrade guidance" in the release notes. In short: set `timezone`, review the
calendars and the VIOS and PowerHA settings (`vios_sizing`, `ha_sizing`, `standby_vps`), expect the first run and the
first history update to be uncached, and run the estate as one planning cycle.

## Components

| Program | Language | Role |
|---|---|---|
| `nfit-stage-influxdb` | Python | Stages InfluxDB (njmon) data, PhysB and pool evidence into `stage/<serial>` |
| `nfit-stage-nmon` | Perl | Stages NMON files into the same layout |
| `nfit` | Perl | Single-pass engine: percentiles, peaks, clipping and growth over the staged data |
| `nfit-profile` | Perl | Sizing: profiles, tiers, entitlement and VP recommendations, roles, pools, planning cycles, history, rationale and CSV |
| `nfit-forecast` | Python | Forecasting from the history, seasonal events and the model tournament (own repository) |
| `nfit-plot` | Python | Capacity charts of frame scenarios |
| `scripts/run-nfit-cycle-parallel` | Bash | Runs a planning cycle over several managed systems |
| `scripts/nfit-package` | Bash | Builds the release archive |

## Core Methodology

nFit sizes each LPAR on the credible peaks and percentiles of its measured CPU use in its business hours, with
growth, run-queue and VP-width evidence, and a guarantee by service tier. Where the data holds PhysB and pool
observations, a reduction is checked against the pool contention actually observed. The sizing policy and its
version are defined in the *Tier-Aware CPU and VCPU Right-Sizing Policy Contract*; the rationale of every run states
the policy version and explains each figure.

There is also a Python-based animation of the basic smoothing principles at `examples/animate-nfit.py`.

## Contributing

Contributions are welcome and encouraged! Whether it’s reporting a bug, suggesting an enhancement, improving documentation, or submitting code — your help makes the project better.

Ways to contribute:
	•	💡 Open a Discussion to ask questions or propose ideas.
	•	🐞 File an Issue for bugs, feature requests, or enhancements.
	•	🔧 Fork the repository and submit a Pull Request (PR) for improvements.
	•	📚 Help improve documentation or usage examples.

Guidelines:
	•	Please ensure your changes are clear, concise, and tested where applicable.
	•	Follow the existing code style and structure.
	•	For significant changes, open a discussion first to avoid duplicated work.

Optional:

If your contribution relates to commercial or enterprise use cases, please feel free to start a Discussion labelled enquiry.

## 👤 Author

Developed and maintained by Niël Lambrechts.

## Support

nFit is offered as a free and open-source tool, licensed under the GNU AGPL v3.0. If you find it useful and would like to support its ongoing development, maintenance, and the addition of new features, please consider making a small donation.

Your support helps to dedicate more time to improving nFit and is greatly appreciated!

* **PayPal:** `https://paypal.me/NielLambrechts`
* **Bitcoin (BTC):** `3MuQ5SRyVG8UjQzeuSjpqhNGPm92dcU26t`

Thank you for your support!

## ⚙️  Value-Added Commercial Services

In some cases, it may be possible to arrange access to enhanced features such as:
- Automated generation of managed system and virtual machine (LPAR) configuration data
- Extensive system health check scripts tailored to AIX and Linux on Power environments

Provision of such services is subject to commercial terms and may involve prior consultation with existing service providers or partners. These options are considered on a case-by-case basis and may not be immediately available.

For commercial or collaboration enquiries, please open a [GitHub Discussion](https://github.com/niel-lambrechts/nfit/discussions) with the `enquiry` label.

## License

This project is licensed under the [GNU AFFERO GENERAL PUBLIC LICENSE (AGPL-3.0)](LICENSE) - see the LICENSE file for details.

## Contributors

Special thanks to Dewalt Claassen (Senior Capacity Planner at [MentPro Computer Services](https://mentpro.co.za)) for his invaluable insights and recommendations on the statistical methodology and tiering strategy, which helped to shape the nFit sizing approach.

## 🔖 Keywords
AIX · NMON · Capacity Planning · Right-Sizing · IBM Power · Linux on Power · Performance Tuning · Shell Scripting
