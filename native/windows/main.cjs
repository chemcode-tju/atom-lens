'use strict';

const {app, BrowserWindow, dialog, ipcMain, Menu, nativeTheme, screen} = require('electron');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const {StructureSaves, validName} = require('./structure-save.cjs');
const {isValidUpdateInstallerPath, safeSaveDirectory, readInitialThemeMode, computeWindowBounds} = require('./window-helpers.cjs');
const structureSaves = new StructureSaves();

const resourceRoot = path.join(process.resourcesPath, 'atom-lens');
const appInstallDir = path.dirname(process.execPath);
const python = path.join(resourceRoot, process.platform === 'win32' ? 'python/python.exe' : 'python/bin/python3');
let backend, baseURL, window, ready = false, stopping = false;
let language = 'en';
let pendingPaths = [];
let updateInProgress = false;
let lastSaveDir = '';
let startMaximized = false;
let windowStateTimer = null;

async function cleanupUpdateInstaller(installer) {
  if (!isValidUpdateInstallerPath(installer)) return;
  const folder = path.dirname(installer);
  // The setup process may still be unwinding as it launches the updated app.
  for (let attempt = 0; attempt < 12; attempt += 1) {
    try {
      await fs.promises.rm(installer, {force: true});
      await fs.promises.rmdir(folder);
      return;
    } catch (error) {
      if (!['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) return;
      await new Promise(resolve => setTimeout(resolve, 500));
    }
  }
}

function text(zh, en) {
  return language === 'zh-CN' ? zh : en;
}

function startBackend() {
  const environment = {...process.env};
  delete environment.PYTHONHOME;
  delete environment.PYTHONPATH;
  backend = spawn(python, ['-I', '-X', 'utf8', '-B', '-u', path.join(resourceRoot, 'native/desktop_host.py')], {
    cwd: resourceRoot, env: environment, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true,
  });
  let diagnostic = '';
  backend.stderr.setEncoding('utf8').on('data', chunk => { diagnostic = (diagnostic + chunk).slice(-4000); });
  backend.stdin.on('error', () => {}); // The worker may exit before its stdin is closed.
  const output = readline.createInterface({input: backend.stdout});
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('The bundled runtime did not start in 30 seconds.')), 30000);
    backend.once('error', reject);
    backend.once('exit', code => {
      clearTimeout(timer);
      reject(new Error(diagnostic.trim() || `The bundled runtime exited (${code}).`));
    });
    output.once('line', line => {
      clearTimeout(timer);
      if (!/^http:\/\/127\.0\.0\.1:\d{1,5}\/[\w-]{43}\/$/.test(line)) {
        reject(new Error('Invalid response from the bundled runtime.'));
      } else {
        resolve(line);
      }
    });
  });
}

function localResource(value) {
  return value === 'about:blank' || value.startsWith(baseURL);
}

let waitingForDocument = false, presented = false;
function presentWorkspace() {
  if (presented || !window || window.isDestroyed() || stopping) return;
  presented = true;
  if (startMaximized) window.maximize();
  window.show();
}

function rememberSaveDirectory(candidate) {
  const safe = safeSaveDirectory(candidate, {documentsDir: app.getPath('documents'), appDir: appInstallDir});
  if (safe && candidate && path.resolve(safe).toLowerCase() === path.resolve(candidate).toLowerCase()) {
    lastSaveDir = safe;
  }
}

function readWindowState(statePath) {
  try {
    return JSON.parse(fs.readFileSync(statePath, 'utf8'));
  } catch {
    return null;
  }
}

function writeWindowState(statePath) {
  if (!window || window.isDestroyed() || window.isMinimized()) return;
  try {
    const bounds = window.getNormalBounds();
    const payload = {...bounds, maximized: window.isMaximized()};
    fs.mkdirSync(path.dirname(statePath), {recursive: true});
    fs.writeFileSync(statePath, JSON.stringify(payload), 'utf8');
  } catch {
    // Ignore transient preference write errors during shutdown.
  }
}

function deliverPaths(paths) {
  if (!paths.length) return;
  if (ready && window && !window.isDestroyed()) {
    waitingForDocument = true;
    void window.webContents.executeJavaScript(`window.atomLensOpenPaths(${JSON.stringify(paths)})`);
  } else {
    pendingPaths.push(...paths);
  }
}

async function choosePaths(action, directory) {
  const properties = action === 'openFiles' ? ['openFile', 'multiSelections'] : ['openDirectory'];
  const titles = {
    openFiles: text('打开结构文件', 'Open Structure Files'),
    openFolder: text('打开结构目录', 'Open Structure Folder'),
    chooseDirectory: text('选择保存目录', 'Choose Export Folder'),
  };
  const defaultPath = safeSaveDirectory(directory || lastSaveDir, {
    documentsDir: app.getPath('documents'), appDir: appInstallDir,
  });
  const {canceled, filePaths} = await dialog.showOpenDialog(window, {title: titles[action], properties, defaultPath});
  const paths = canceled ? [] : filePaths;
  if (paths.length) {
    rememberSaveDirectory(action === 'openFiles' ? path.dirname(paths[0]) : paths[0]);
  }
  return action === 'chooseDirectory' ? {path: paths[0] || ''} : {paths};
}

function registerBridge(preferences) {
  ipcMain.handle('atomlens:native', async (event, action, params = {}) => {
    const contents = window?.webContents;
    if (!contents || event.sender !== contents || event.senderFrame !== contents.mainFrame ||
        event.senderFrame.url !== baseURL) throw new Error('Invalid Atom Lens window.');
    switch (action) {
      case 'prepareUpdate':
        updateInProgress = true;
        return {};
      case 'cancelUpdate':
        updateInProgress = false;
        return {};
      case 'restartForUpdate':
        if (updateInProgress) {
          updateInProgress = false;
          setImmediate(() => app.quit());
        }
        return {};
      case 'openFiles':
      case 'openFolder':
      case 'chooseDirectory':
        return choosePaths(action, params.directory);
      case 'structureBegin': {
        if (!validName(params.name, params.size)) throw Error('Invalid structure filename.');
        const extension = path.extname(params.name).slice(1);
        const dir = safeSaveDirectory(params.directory || lastSaveDir, {
          documentsDir: app.getPath('documents'), appDir: appInstallDir,
        });
        const choice = await dialog.showSaveDialog(window, {
          defaultPath: path.join(dir, params.name),
          ...(extension ? {filters: [{name: 'Structure', extensions: [extension]}]} : {}),
        });
        if (choice.canceled || !choice.filePath || contents.isDestroyed() || event.senderFrame !== contents.mainFrame)
          return {cancelled: true};
        rememberSaveDirectory(path.dirname(choice.filePath));
        return structureSaves.begin(choice.filePath, params);
      }
      case 'structureAppend':
      case 'structureFinish':
      case 'structureCancel':
        return structureSaves.process(action, params);
      case 'saveAtomPaths': {
        const text = params.text;
        if (typeof text !== 'string' || text.length > 1048576 ||
            !text.startsWith('# Atom Lens | 3D paths in angstrom | frames ')) throw new Error('Invalid path data');
        const dir = safeSaveDirectory(lastSaveDir, {
          documentsDir: app.getPath('documents'), appDir: appInstallDir,
        });
        const choice = await dialog.showSaveDialog(window, {
          defaultPath: path.join(dir, 'Atom Lens Paths.obj'), filters: [{name: 'Wavefront OBJ', extensions: ['obj']}],
        });
        if (choice.canceled || !choice.filePath) return {saved: false};
        if (path.extname(choice.filePath).toLowerCase() !== '.obj') throw new Error('Use the .obj extension');
        await fs.promises.writeFile(choice.filePath, text, 'utf8');
        rememberSaveDirectory(path.dirname(choice.filePath));
        return {saved: true};
      }
      case 'readLanguage':
        return {language};
      case 'setLanguage':
        if (['en', 'zh-CN'].includes(params.language) && language !== params.language) {
          language = params.language;
          fs.mkdirSync(path.dirname(preferences), {recursive: true});
          fs.writeFileSync(preferences, language, 'utf8');
        }
        return {};
      case 'setAppearance':
        if (['light', 'dark', 'system'].includes(params.mode)) nativeTheme.themeSource = params.mode;
        window.setBackgroundColor(params.dark === true ? '#151517' : '#ffffff');
        return {};
      case 'ready':
        ready = true;
        deliverPaths(pendingPaths.splice(0));
        setTimeout(presentWorkspace, 1200);
        return {};
      case 'viewerReady':
        if (!waitingForDocument) presentWorkspace();
        return {};
      case 'documentReady':
        presentWorkspace();
        return {};
      default:
        throw new Error('Unsupported Atom Lens action.');
    }
  });
}

async function createWindow() {
  language = app.getLocale().startsWith('zh') ? 'zh-CN' : 'en';
  const preferences = path.join(app.getPath('userData'), 'language.txt');
  try {
    const saved = fs.readFileSync(preferences, 'utf8');
    if (['en', 'zh-CN'].includes(saved)) language = saved;
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  nativeTheme.themeSource = readInitialThemeMode(path.join(localAppData, 'Atom Lens', 'viewer.json'));
  const windowStatePath = path.join(app.getPath('userData'), 'window-state.json');
  const {maximized, ...windowBounds} = computeWindowBounds(readWindowState(windowStatePath), screen.getAllDisplays());
  startMaximized = maximized;
  baseURL = await startBackend();
  Menu.setApplicationMenu(null);
  window = new BrowserWindow({
    title: 'Atom Lens', ...windowBounds, minWidth: 640, minHeight: 480,
    icon: path.join(resourceRoot, 'AtomLens.ico'), show: false,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#151517' : '#ffffff',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true,
      nodeIntegration: false, partition: 'atom-lens',
    },
  });
  const scheduleWindowState = () => {
    clearTimeout(windowStateTimer);
    windowStateTimer = setTimeout(() => writeWindowState(windowStatePath), 250);
  };
  for (const eventName of ['resize', 'move', 'maximize', 'unmaximize']) {
    window.on(eventName, scheduleWindowState);
  }
  window.on('close', () => {
    clearTimeout(windowStateTimer);
    writeWindowState(windowStatePath);
  });
  registerBridge(preferences);
  const contents = window.webContents;
  contents.on('render-process-gone', () => structureSaves.close());
  contents.on('destroyed', () => structureSaves.close());
  contents.on('did-start-navigation', (_event, _url, inPlace, main) => {
    if (main && !inPlace) structureSaves.close();
  });
  const session = contents.session;
  session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  session.setPermissionCheckHandler(() => false);
  session.webRequest.onBeforeRequest({urls: ['http://*/*', 'https://*/*']}, (details, callback) => {
    callback({cancel: !localResource(details.url)});
  });
  contents.on('will-frame-navigate', event => { if (!localResource(event.url)) event.preventDefault(); });
  contents.setWindowOpenHandler(() => ({action: 'deny'}));
  contents.on('before-input-event', (event, input) => {
    if (!ready || input.type !== 'keyDown' || !(input.control || input.meta) || input.alt || input.shift || input.isAutoRepeat) return;
    const shortcut = {o: 'atomLensOpenLocal', k: 'atomLensShowServers'}[input.key.toLowerCase()];
    if (!shortcut) return;
    event.preventDefault();
    void contents.executeJavaScript(`window.${shortcut}()`);
  });
  window.once('ready-to-show', () => setTimeout(presentWorkspace, 6000));
  await contents.loadURL(baseURL);
}

app.setAppUserModelId('org.atom-lens.desktop');
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', (_event, argv) => {
    if (window?.isMinimized()) window.restore();
    window?.focus();
    deliverPaths(argv.slice(1).filter(item => path.isAbsolute(item) && fs.existsSync(item)));
  });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', event => {
    if (updateInProgress) { event.preventDefault(); return; }
    if (!backend?.pid || backend.exitCode !== null || backend.signalCode !== null) return;
    event.preventDefault();
    if (stopping) return;
    stopping = true;
    const timeout = setTimeout(() => backend.kill(), 8000);
    backend.once('close', () => { clearTimeout(timeout); app.quit(); });
    backend.stdin.end();
  });
  if (app.isPackaged) {
    const args = process.argv.slice(1);
    if (args[0] === '--atom-lens-cleanup') {
      void cleanupUpdateInstaller(args[1]);
      args.splice(0, 2);
    }
    pendingPaths = args.filter(item => path.isAbsolute(item) && fs.existsSync(item));
  }
  app.whenReady().then(createWindow).catch(error => {
    dialog.showErrorBox('Atom Lens', error.message);
    app.quit();
  });
}
