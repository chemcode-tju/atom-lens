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
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-macOS-arm64.dmg"><strong>Mac · Apple Silicon</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-macOS-x86_64.dmg"><strong>Mac · Intel</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-Windows-x64-Setup.exe"><strong>Windows · x64</strong></a> &nbsp; · &nbsp;
  <a href="https://github.com/chemcode-tju/atom-lens/releases/download/v0.0.5/Atom-Lens-0.0.5-Windows-arm64-Setup.exe"><strong>Windows · ARM64</strong></a>
</p>
<p align="center">
  <a href="README.zh-CN.md">简体中文</a> · <a href="https://github.com/chemcode-tju/atom-lens/releases/tag/v0.0.5">v0.0.5 release notes</a> · <a href="#quick-start">Quick start</a> · <a href="https://chemcode-tju.github.io/atom-lens/">Gallery</a>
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

### What’s new in v0.0.5

- **In-app update badge and progress bar.** A red dot appears when a newer GitHub release is available. Click **Update Now** to download with a live progress bar, verify SHA-256 and restart directly into the new version.
- **Built-in LAMMPS `data` and crystal `CIF`.** Open standalone LAMMPS `data` files and standard crystal `CIF` files out of the box on Windows, macOS and remote Linux servers without installing ASE.
- **GROMACS `GRO` fallback and `TRR + GRO`.** When `gmx` or `MDAnalysis` is absent, GROMACS directories automatically fall back to `.gro` (including `TRR + GRO`) instead of stopping on `.tpr`/`.top`.
- **Windows polish.** Preserves backslash `Include` paths in Windows SSH configs, hides console flashes for optional external tools, and improves Windows FFmpeg/conda discovery.

### Highlights from v0.0.4

- Open **gzip trajectories** directly over SSH or locally. The first frame appears while the host indexes the compressed stream in memory. No uncompressed copy is created.
- Use **+** on the current host or right-click it to choose another. Drag a tab onto another to compare two runs. Drag between tabs to reorder them.
- **Download original** keeps the bytes and compression. **Export structure** writes all, selected or visible atoms from the current frame as Extended XYZ, XYZ or POSCAR.
- [Try the synthetic Cu–CO–K interface](examples/aqueous-interface.extxyz) in **Display → Water → Water gel**. Pick potassium through the translucent water layer or switch back to individual atoms. [Compare four new finishes](docs/images/atom-finishes.png)

![The same Cu interface with individual waters, a translucent water layer and solvent hidden](docs/images/water-gel.png)

## Structure analysis

**Bring your own atom properties.** Open the [41-frame Cu demo](examples/property-wave.extxyz), then choose **Display → Properties & analysis**. Set color to `charge`, size to `local_order`, arrows to `forces` and filter `layer` to `upper`. Drag across the histogram to narrow the range. [Track one atom over time](docs/images/analysis-charge.png) or reapply a filter at every frame.

[![A Cu layer colored by charge, sized by a custom property and annotated with force vectors](docs/images/analysis-properties.png)](docs/property-analysis.md)

Both installers include the analysis tools and [MCP controls](docs/mcp.md). Open the motion and surface tutorial to follow C #37 across a periodic boundary in a synthetic trajectory, or [measure the solvent-accessible area of the copper slab](docs/paths-sasa.md).

| Question | Try this |
| --- | --- |
| When did a bond angle change? | [Select 2–4 atoms in order](docs/property-analysis.md), plot distance, angle or signed dihedral and click the curve to revisit a frame. |
| Where did the adsorbate go? | Open the [Cu + CO example](examples/path-sites.extxyz), select C #37 and click **Paths**. Follow the 3D line across cell edges, click a nearest-Cu change to revisit a frame, or save the line as OBJ on desktop. |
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

Both installers include the runtime for basic viewing. Open [water.xyz](examples/water.xyz) or drop a calculation folder into the app. Replay the tour from **Open & Connect → Getting Started**.

| Platform | Installation |
| --- | --- |
| macOS 12+ · Apple Silicon / Intel | Download `macOS-arm64.dmg` (M1–M4) or `macOS-x86_64.dmg` (Intel), open the DMG and drag **Atom Lens** into **Applications**. The app uses an ad-hoc signature and has no Apple notarization. |
| Windows 10/11 · x64 / ARM64 | Run `Windows-x64-Setup.exe` (standard Intel/AMD PCs) or `Windows-arm64-Setup.exe` (Snapdragon / Apple Silicon Windows VMs) and launch **Atom Lens** from Start. Installers are unsigned. Windows OpenSSH Client is needed only for remote access. |

**Updating**

Choose **Open & Connect → Check for Updates… → Update Now** (a red dot notifies you when a new release is out). If an older build only offers a browser download, install v0.0.5 manually once. [Releases and SHA-256 checksums](https://github.com/chemcode-tju/atom-lens/releases)

<details>
<summary><strong>Connect a Linux server</strong></summary>

Use an existing OpenSSH host alias or enter `user@host`. The server needs Python 3.9+ and key or agent authentication. Choose **Install / Update**, then **Connect**. The app transfers the backend over SSH without requiring sudo or server-side GitHub access. Paste an absolute file or folder path in the browser and press **Enter**.

</details>

<details>
<summary><strong>Use the same viewer in Codex</strong></summary>

On Mac, choose **Open & Connect → Codex Plugin… → Install in Codex** and reopen the chat. Try asking “Open the POSCAR in this directory with Atom Lens.” If an older installation shows **Reinstall to sync**, do that once. The local sidebar then loads the viewer from the app in Applications.

For remote Codex, select **Add the Codex plugin if missing** on first install. When you first open an updated Mac app in Applications, it updates the managed local plugin and saved server backends and plugins. Check **Check for Updates → Plugins and backends** to retry individual hosts. Atom Lens reloads between requests. Older connections may need a reconnect in Codex. Reopen structures after a reload.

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

Source code is licensed under the [MIT License](LICENSE). Third-party licenses cover [3Dmol.js](plugin/web/vendor/LICENSE-3Dmol.txt) and the [Mol* XTC decoder (MIT)](plugin/web/vendor/LICENSE-Molstar.txt).
