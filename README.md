<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="design/atom-lens-dark.svg">
    <img src="design/atom-lens.svg" alt="" width="68">
  </picture>
</p>

<h1 align="center">Atom Lens</h1>

<p align="center">
  <strong>Explore atomic structures and MD trajectories where your simulations run.</strong><br>
  Open a local file, stream frames over SSH, or inspect a structure in the Codex sidebar.
</p>

<p align="center">
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.7/Atom-Lens-0.0.7-macOS-arm64.dmg"><strong>Mac · Apple Silicon</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.7/Atom-Lens-0.0.7-macOS-x86_64.dmg"><strong>Mac · Intel</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.7/Atom-Lens-0.0.7-Windows-x64-Setup.exe"><strong>Windows · x64</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.7/Atom-Lens-0.0.7-Windows-arm64-Setup.exe"><strong>Windows · ARM64</strong></a>
</p>
<p align="center">
  <a href="README.zh-CN.md">简体中文</a> · <a href="https://github.com/chemcode-tju/atom-lens/releases/tag/v0.0.7">v0.0.7 release notes</a> · <a href="#quick-start">Quick start</a> · <a href="https://chemcode-tju.github.io/atom-lens/">Gallery</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/workspace-dark.png">
  <img width="100%" alt="Atom Lens split view with color-coded hemoglobin chains and a silver–water interface viewed in the XZ plane at frame 37" src="docs/images/workspace-light.png">
</picture>

<p align="center"><sub>Hemoglobin (<a href="https://www.rcsb.org/structure/4HHB">PDB 4HHB</a>) and an XZ view of a model silver–water interface. Each pane keeps its own camera, frame and display settings.</sub></p>

## From a calculation folder to a single atom

- **Leave large files on the cluster.** Open a Linux calculation directory over SSH. Atom Lens finds companion files, shows the first frame and fetches more as you scrub. Reopen a growing trajectory to include newly written frames.
- **Compare two runs.** Put local and remote files side by side. Enter a frame number, tap **← / →** for one frame or hold to shuttle at 2×. Toggle periodic wrapping with **⌥W** on Mac or **Alt+W** on Windows.
- **Isolate a site.** Click or drag with **Select**. Drag across the same atoms again to deselect them. **Display** edits the selection, or all atoms when nothing is selected. Pick two, three or four atoms to measure distance, angle or dihedral.
- **Inspect proteins.** Isolate a chain, switch between cartoon, ribbon, Cα trace and atomic views, or step through models in PDB and mmCIF files. [See the protein view](docs/images/protein-4hhb.png)
- **Export the view.** Choose a [lighting preset](docs/desktop.md#原子光影), edge color and line width. Save a transparent PNG, JPEG or PDF, or encode a frame range as GIF, MOV or MP4 with FFmpeg.

### What’s new in v0.0.7

- **Go from plots to structures.** Run [analysis scripts](docs/analysis-scripts.md) locally or on a server. Click an NEB curve or a heatmap to inspect the matching structures.
- **Compare structures.** Choose a reference point for relative energies or jump to [coordination changes](docs/property-analysis.md#追踪配位事件) along a trajectory.
- **Organize your workspace.** Group [vertical tabs by server](docs/desktop.md#垂直侧栏), reopen recent structures and choose a window theme.

### Working with trajectories

- Open **gzip trajectories** directly over SSH or locally. The first frame appears while the host indexes the compressed stream in memory. No uncompressed copy is created.
- Click **+** for a new tab on the current host, Shift-click to pick a file or right-click to switch hosts. Drag one tab onto another to compare two runs. Drag between tabs to reorder them.
- **Download original** keeps the bytes and compression. **Export structure** writes all, selected or visible atoms from the current frame as Extended XYZ, XYZ or POSCAR.
- [Try the synthetic Cu–CO–K interface](examples/aqueous-interface.extxyz) in **Display → Water → Water gel**. Pick potassium through the translucent water layer or switch back to individual atoms. [Compare four new finishes](docs/images/atom-finishes.png)

![The same Cu interface with individual waters, a translucent water layer and solvent hidden](docs/images/water-gel.png)

## Structure analysis

**Bring your own atom properties.** Open the [41-frame Cu demo](examples/property-wave.extxyz), then choose **Analysis → Properties & analysis**. Set color to `charge`, size to `local_order`, arrows to `forces` and filter `layer` to `upper`. Drag across the histogram to narrow the range. [Track one atom over time](docs/images/analysis-charge.png) or reapply a filter at every frame.

[![A Cu layer colored by charge, sized by a custom property and annotated with force vectors](docs/images/analysis-properties.png)](docs/property-analysis.md)

Open **Settings → Getting Started → All topics** to browse the illustrated cards. In **Click a point to revisit its frame**, open the synthetic CO example and run [CO pair distance](plugin/recipes/co_distance.py) from **Analysis → Analysis scripts**. Click the minimum to see the closest approach. You can also [trace atoms in 3D and measure solvent-accessible area](docs/paths-sasa.md) or [control the viewer via MCP](docs/mcp.md).

| Question | Try this |
| --- | --- |
| When did a bond angle change? | [Select 2–4 atoms in order](docs/property-analysis.md), plot distance, angle or signed dihedral and click the curve to revisit a frame. |
| Where did the adsorbate go? | Open the [Cu + CO example](examples/path-sites.extxyz), select C #37 and click **Paths**. Follow the 3D line across cell edges, click a nearest-Cu change to revisit a frame, or save the line as OBJ on desktop. |
| When did Cu neighbors change? | Select C #37 in the same example. Choose **Plot → Coordination events**, set Cu, 2.5 Å and 2 frames, then [jump to the first change at 160 fs](docs/property-analysis.md#追踪配位事件). |
| How much surface is accessible? | In **Analysis → Surface**, choose Cu and a probe radius. Compare the [upper face with and without surrounding atoms](docs/paths-sasa.md), inspect per-atom areas and plot SASA over time. |
| Which atoms moved? | Align reference structures, map displacement and cut the view with a plane normal or Miller indices. |
| Where did the surface reconstruct? | [Color Cu by coordination](docs/images/analysis-copper.png), then click a histogram bar to isolate one group or copy its atom IDs and coordinates. |
| What surrounds a metal center? | [Open a 5 Å neighborhood](docs/images/analysis-site.png) with complete residues, nearby waters and a linked sequence. |
| Which frame or atom moved most? | [Click an RMSD or RMSF plot](docs/images/analysis-rmsd.png) to jump to a frame or select an atom. Fit and measure different groups. |
| Where does the density change? | [Inspect VASP grids](docs/images/analysis-volume.png) with signed isosurfaces, lattice slices and plane averages. |

[Illustrated guide and checks (中文)](docs/analysis.md) · [Build Cu examples](examples/build_cu_surfaces.py) · [Build VASP test grids](examples/build_vasp_grids.py)

## Try it in three frames

Open the [synthetic proton-transfer trajectory](examples/proton-transfer.extxyz), enable **Display → Water ion candidates** and press **→** twice. Click the counters in the upper right to locate the atoms.

| 1 · H₃O⁺ and OH⁻ candidates | 2 · Shared hydrogen | 3 · Neutral water |
| :---: | :---: | :---: |
| ![Pink hydronium and blue hydroxide candidates](docs/images/ion-pair.png) | ![A hydrogen shared by two oxygens in amber](docs/images/shared-proton.png) | ![The two sites now appear as neutral water](docs/images/neutral-water.png) |

The highlights use O–H geometry. Adsorbed OH can also match. At an interface, restrict the results to water oxygens and inspect adjacent frames before assigning a reaction. [Method and limits](docs/desktop.md#定位水离子候选)

## Quick start

Both installers include the runtime for basic viewing. Open [water.xyz](examples/water.xyz) or drop a calculation folder into the app. Reopen the cards at any time from **Settings → Getting Started**.

| Platform | Installation |
| --- | --- |
| macOS 12+ · Apple Silicon / Intel | Download `macOS-arm64.dmg` (M1–M4) or `macOS-x86_64.dmg` (Intel), open the DMG and drag **Atom Lens** into **Applications**. The app uses an ad-hoc signature and has no Apple notarization. |
| Windows 10/11 · x64 / ARM64 | Run `Windows-x64-Setup.exe` (standard Intel/AMD PCs) or `Windows-arm64-Setup.exe` (Snapdragon / Apple Silicon Windows VMs) and launch **Atom Lens** from Start. Installers are unsigned. Windows OpenSSH Client is needed only for remote access. |

**Updating**

Choose **Settings → Check for Updates… → Update Now** (a red dot notifies you when a new release is out). If an older build only offers a browser download, install v0.0.7 manually once. [Releases and SHA-256 checksums](https://github.com/chemcode-tju/atom-lens/releases)

<details>
<summary><strong>Open a file over SSH</strong></summary>

In **Servers**, choose a saved OpenSSH or Codex host, enter `user@host`, or paste a command such as `ssh -p 2222 user@cluster`. Click **Connect & Browse**. Verify the host fingerprint when prompted. Paste the absolute path to a file or directory and press **Enter**.

The app looks for Python 3.9+ and sets up a viewer under your account. No agent, administrator rights or GitHub access on the server are required. For a restricted account, choose **Advanced → Read-only SFTP**. This uses local temporary copies of the files you select. Include companion files and allow space for the full download.

</details>

<details>
<summary><strong>Use Codex, Antigravity or DeepSeek Harness</strong></summary>

Go to **Settings → Manage Plugins**. Choose the computer where the agent runs, then the client. Click **Install**, or choose **Ask an agent…** to have a local Codex or Antigravity CLI recommend a setup plan. Atom Lens applies the plan only to the selected target. The optional agent step uses your model quota.

| Client | Try it in a new conversation |
| --- | --- |
| Codex | “Open the POSCAR in this directory with Atom Lens.” |
| Antigravity | Open **Atom Lens** in the side panel, or ask for a trajectory analysis. |
| DeepSeek Harness | Pick the active profile, e.g. Desktop or ACP. Ask for the distance between atoms 1 and 2 in an absolute XYZ path. This integration provides read-only inspection and analysis. |

Install separately for each SSH account. **Check plugin** shows the detected environment. Expand **Custom paths** to override it. [Setup and MCP examples](docs/mcp.md)

</details>

<details>
<summary><strong>Get help or report a problem</strong></summary>

Open **About → Diagnostics & feedback**. Review the current session’s diagnostic codes, copy or export the report, or ask your local Codex CLI to interpret it. No Atom Lens plugin is needed for diagnosis. The GitHub button opens a draft with recent events for you to review before submitting.

</details>

<details>
<summary><strong>Install the plugin from source</strong></summary>

```sh
git clone https://github.com/chemcode-tju/atom-lens.git
cd atom-lens
python3 install.py
```

</details>

## Supported Formats & Optional Dependencies

| Formats / Features | Extra Dependency |
| --- | --- |
| XYZ / extxyz, VASP (`POSCAR` / `CONTCAR` / `XDATCAR`), ASE `.traj`, LAMMPS text `dump` & standalone `data`, standard crystal `CIF`, GROMACS `.gro`, `XTC + GRO` & `TRR + GRO`, CP2K `.xyz` + `.cell` | None (built-in) |
| PDB and Cartesian mmCIF (`.pdb`, `.cif`, `.mmcif`, up to 1,000,000 atom records per model) | None (built-in) |
| Non-P1 crystal CIF without symmetry operations, LAMMPS `hybrid` data | `ase` |
| `.lammpstrj.gz`, `.dump.gz`, `.xyz.gz`, `.extxyz.gz` | Built in. Update the file host as well for SSH. |
| GROMACS `GRO + TOP/ITP` (or `XTC + GRO + TOP`) | `MDAnalysis` (+ GROMACS library / `GMXLIB` for standard force fields) |
| GROMACS `TRR + TPR` / `XTC + TPR` | `GROMACS` (compatible with the TPR version) |
| Animation export (`GIF` / `MOV` / `MP4`) | `FFmpeg` |

Install optional dependencies on the host that reads the files or encodes the animation. For SSH, select the Python interpreter in the server settings. For a source installation, activate the environment before running `python install.py`.

## Documentation

The following guides are available in Chinese.

- [Standalone Mac App & Remote SSH](docs/desktop.md)
- [Usage Guide & FAQ](docs/usage.md)
- [Installation, Dependencies & Uninstall](docs/installation.md)
- [Development & Architecture](docs/development.md) · [macOS Packaging](docs/macos-release.md) · [Changelog](CHANGELOG.md)

## License

Source code is licensed under the [MIT License](LICENSE). Third-party notices cover [3Dmol.js](plugin/web/vendor/LICENSE-3Dmol.txt), the [Mol* XTC decoder](plugin/web/vendor/LICENSE-Molstar.txt), [Phosphor Icons](plugin/web/ui-icons.svg), [Harness](plugin/web/vendor/Harness-LICENSE.txt) and [Chem-Agent](plugin/web/vendor/Chem-Agent-LICENSE.txt).
