'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const resources = process.env.ATOM_LENS_TEST_RESOURCES;
const {
  isInsideDirectory,
  isValidUpdateInstallerPath,
  safeSaveDirectory,
  readInitialThemeMode,
  computeWindowBounds,
} = require(resources ? path.join(resources, 'app/window-helpers.cjs') : '../native/windows/window-helpers.cjs');

// 1. Update installer path validation across Windows 8.3 short/long paths & case variants
{
  const realpaths = new Map([
    ['C:\\Users\\LONGUS~1\\AppData\\Local\\Temp', 'C:\\Users\\LongUserName\\AppData\\Local\\Temp'],
    ['C:\\Users\\LongUserName\\AppData\\Local\\Temp', 'C:\\Users\\LongUserName\\AppData\\Local\\Temp'],
  ]);
  const mockRealpath = p => realpaths.get(p) || p;

  assert.equal(
    isValidUpdateInstallerPath(
      'C:\\Users\\LongUserName\\AppData\\Local\\Temp\\atomlens-update-a1b2c3d4\\AtomLens-Update.exe',
      'C:\\Users\\LONGUS~1\\AppData\\Local\\Temp',
      'win32',
      mockRealpath,
    ),
    true,
  );
  assert.equal(
    isValidUpdateInstallerPath(
      'c:\\users\\longusername\\appdata\\local\\temp\\atomlens-update-A1B2C3D4\\atomlens-update.exe',
      'C:\\Users\\LONGUS~1\\AppData\\Local\\Temp',
      'win32',
      mockRealpath,
    ),
    true,
  );
  // Reject wrong filename, wrong parent folder name, outside temp, and relative paths
  assert.equal(
    isValidUpdateInstallerPath(
      'C:\\Users\\LongUserName\\AppData\\Local\\Temp\\atomlens-update-a1b2c3d4\\evil.exe',
      'C:\\Users\\LONGUS~1\\AppData\\Local\\Temp',
      'win32',
      mockRealpath,
    ),
    false,
  );
  assert.equal(
    isValidUpdateInstallerPath(
      'C:\\Users\\LongUserName\\AppData\\Local\\Temp\\other-folder\\AtomLens-Update.exe',
      'C:\\Users\\LONGUS~1\\AppData\\Local\\Temp',
      'win32',
      mockRealpath,
    ),
    false,
  );
  assert.equal(
    isValidUpdateInstallerPath(
      'D:\\Downloads\\atomlens-update-a1b2c3d4\\AtomLens-Update.exe',
      'C:\\Users\\LONGUS~1\\AppData\\Local\\Temp',
      'win32',
      mockRealpath,
    ),
    false,
  );
  assert.equal(isValidUpdateInstallerPath('atomlens-update-a1b2c3d4\\AtomLens-Update.exe', 'C:\\Temp', 'win32', p => p), false);
}

// 2. Safe save directory rejects $INSTDIR\app and its subdirectories (including case variants)
{
  const appDir = 'C:\\Users\\Alice\\AppData\\Local\\Programs\\Atom Lens\\app';
  const docs = 'C:\\Users\\Alice\\Documents';
  const existing = new Set([
    appDir,
    appDir.toLowerCase(),
    `${appDir}\\resources\\atom-lens`,
    docs,
    'D:\\Calculations',
  ]);
  const opts = {
    documentsDir: docs,
    appDir,
    existsSync: p => existing.has(p),
    platform: 'win32',
    realpathFn: p => p,
  };
  assert.equal(isInsideDirectory(`${appDir}\\resources\\atom-lens`, appDir, 'win32', p => p), true);
  assert.equal(isInsideDirectory(appDir.toLowerCase(), appDir, 'win32', p => p), true);
  assert.equal(isInsideDirectory('C:\\Users\\Alice\\AppData\\Local\\Programs\\Atom Lens\\app-exports', appDir, 'win32', p => p), false);
  assert.equal(safeSaveDirectory(appDir, opts), docs);
  assert.equal(safeSaveDirectory(`${appDir}\\resources\\atom-lens`, opts), docs);
  assert.equal(safeSaveDirectory(appDir.toLowerCase(), opts), docs);
  assert.equal(safeSaveDirectory('D:\\Calculations', opts), 'D:\\Calculations');
  assert.equal(safeSaveDirectory('D:\\Missing', opts), docs);
  assert.equal(safeSaveDirectory('', opts), docs);
}

// 3. Initial theme mode reader handles valid, corrupt, and missing viewer.json
{
  assert.equal(readInitialThemeMode('v.json', () => '{"mode":"dark","fontSize":16}'), 'dark');
  assert.equal(readInitialThemeMode('v.json', () => '{"mode":"light"}'), 'light');
  assert.equal(readInitialThemeMode('v.json', () => '{"mode":"system"}'), 'system');
  assert.equal(readInitialThemeMode('v.json', () => '{"mode":"purple"}'), 'system');
  assert.equal(readInitialThemeMode('v.json', () => '{bad json'), 'system');
  assert.equal(readInitialThemeMode('v.json', () => { throw Object.assign(new Error('ENOENT'), {code: 'ENOENT'}); }), 'system');
}

// 4. Window bounds adapt to 1080p @ 150% laptops, restore saved bounds, recover offscreen monitors, and keep maximized
{
  const laptop = [{workArea: {x: 0, y: 0, width: 1280, height: 680}}];
  const initial = computeWindowBounds(null, laptop);
  assert.equal(initial.maximized, false);
  assert.equal(initial.width, 1160);
  assert.equal(initial.height, 640);
  assert.equal('x' in initial, false);
  assert.equal('y' in initial, false);
  assert.ok(initial.height <= 640, 'Default height must fit inside 1080p@150% work area');
  assert.ok(initial.width <= 1240, 'Default width must fit inside 1080p@150% work area');

  const dual = [
    {workArea: {x: 0, y: 0, width: 1920, height: 1040}},
    {workArea: {x: 1920, y: 0, width: 1920, height: 1040}},
  ];
  const savedOnSecond = computeWindowBounds({x: 2020, y: 80, width: 1100, height: 760, maximized: false}, dual);
  assert.deepEqual(savedOnSecond, {x: 2020, y: 80, width: 1100, height: 760, maximized: false});

  // Disconnected second monitor falls back to primary work area and clamps position/size
  const recovered = computeWindowBounds({x: 2200, y: 90, width: 1600, height: 900, maximized: true}, [dual[0]]);
  assert.equal(recovered.maximized, true);
  assert.equal(recovered.width, 1600);
  assert.equal(recovered.height, 900);
  assert.equal(recovered.x, 1920 - 1600);
  assert.equal(recovered.y, 90);
}

console.log('Windows shell helpers: temp cleanup paths, safe save dir, theme preload and DPI window bounds passed.');
