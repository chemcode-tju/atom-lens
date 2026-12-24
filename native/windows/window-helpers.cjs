'use strict';

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

function pathModule(platform = process.platform) {
  return platform === 'win32' ? path.win32 : path.posix;
}

function trimTrailingSeparators(value, pmod) {
  const root = pmod.parse(value).root;
  let result = value;
  while (result.length > root.length && (result.endsWith('/') || result.endsWith('\\'))) {
    result = result.slice(0, -1);
  }
  return result;
}

function canonicalPath(value, platform = process.platform, realpathFn = fs.realpathSync.native) {
  const pmod = pathModule(platform);
  if (typeof value !== 'string' || !value) return '';
  let resolved;
  try {
    resolved = realpathFn(value);
  } catch {
    resolved = pmod.resolve(value);
  }
  const trimmed = trimTrailingSeparators(resolved, pmod);
  return platform === 'win32' ? trimmed.toLowerCase() : trimmed;
}

function isInsideDirectory(candidate, directory, platform = process.platform, realpathFn = fs.realpathSync.native) {
  const pmod = pathModule(platform);
  const child = canonicalPath(candidate, platform, realpathFn);
  const parent = canonicalPath(directory, platform, realpathFn);
  if (!child || !parent) return false;
  if (child === parent) return true;
  const rel = pmod.relative(parent, child);
  return Boolean(rel && !rel.startsWith('..') && !pmod.isAbsolute(rel));
}

function isValidUpdateInstallerPath(installer, tmpDir = os.tmpdir(), platform = process.platform, realpathFn = fs.realpathSync.native) {
  const pmod = pathModule(platform);
  if (typeof installer !== 'string' || !pmod.isAbsolute(installer)) return false;
  const base = pmod.basename(installer);
  const matchesName = platform === 'win32'
    ? base.toLowerCase() === 'atomlens-update.exe'
    : base === 'AtomLens-Update.exe';
  if (!matchesName) return false;
  const folder = pmod.dirname(installer);
  if (!/^atomlens-update-[a-z0-9_]{8}$/i.test(pmod.basename(folder))) return false;
  const grandparent = pmod.dirname(folder);
  const canonicalGrandparent = canonicalPath(grandparent, platform, realpathFn);
  const canonicalTmp = canonicalPath(tmpDir, platform, realpathFn);
  return Boolean(canonicalGrandparent && canonicalTmp && canonicalGrandparent === canonicalTmp);
}

function safeSaveDirectory(preferred, {
  documentsDir = '',
  appDir = '',
  existsSync = fs.existsSync,
  platform = process.platform,
  realpathFn = fs.realpathSync.native,
} = {}) {
  const pmod = pathModule(platform);
  for (const candidate of [preferred, documentsDir]) {
    if (typeof candidate !== 'string' || !candidate || !pmod.isAbsolute(candidate)) continue;
    try {
      if (!existsSync(candidate)) continue;
    } catch {
      continue;
    }
    if (appDir && isInsideDirectory(candidate, appDir, platform, realpathFn)) continue;
    return candidate;
  }
  return (typeof documentsDir === 'string' && pmod.isAbsolute(documentsDir)) ? documentsDir : os.homedir();
}

function readInitialThemeMode(viewerJsonPath, readFileSync = fs.readFileSync) {
  try {
    const raw = readFileSync(viewerJsonPath, 'utf8');
    const data = JSON.parse(raw);
    if (data && ['light', 'dark', 'system'].includes(data.mode)) return data.mode;
  } catch {
    // Missing or unreadable preferences fall back to following the OS theme.
  }
  return 'system';
}

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function intersects(a, b) {
  return a.x < b.x + b.width && a.x + a.width > b.x &&
         a.y < b.y + b.height && a.y + a.height > b.y;
}

function computeWindowBounds(saved, displays, {
  defaultWidth = 1160,
  defaultHeight = 780,
  minWidth = 640,
  minHeight = 480,
} = {}) {
  const list = Array.isArray(displays) && displays.length ? displays : [{workArea: {x: 0, y: 0, width: defaultWidth + 40, height: defaultHeight + 40}}];
  const hasSaved = saved && typeof saved === 'object' &&
    ['x', 'y', 'width', 'height'].every(key => Number.isFinite(saved[key])) &&
    saved.width > 0 && saved.height > 0;
  const target = (hasSaved && list.find(display => display?.workArea && intersects(saved, display.workArea))) || list[0];
  const work = target.workArea;
  const maxWidth = Math.max(minWidth, work.width);
  const maxHeight = Math.max(minHeight, work.height);
  if (!hasSaved) {
    return {
      width: Math.min(defaultWidth, Math.max(minWidth, work.width - 40)),
      height: Math.min(defaultHeight, Math.max(minHeight, work.height - 40)),
      maximized: false,
    };
  }
  const width = clamp(Math.round(saved.width), minWidth, maxWidth);
  const height = clamp(Math.round(saved.height), minHeight, maxHeight);
  const x = clamp(Math.round(saved.x), work.x, work.x + work.width - width);
  const y = clamp(Math.round(saved.y), work.y, work.y + work.height - height);
  return {x, y, width, height, maximized: saved.maximized === true};
}

module.exports = {
  canonicalPath,
  isInsideDirectory,
  isValidUpdateInstallerPath,
  safeSaveDirectory,
  readInitialThemeMode,
  computeWindowBounds,
};
