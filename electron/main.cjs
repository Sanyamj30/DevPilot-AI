const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

// Foolproof self-healing bootstrap:
// If executed under Node (e.g. ELECTRON_RUN_AS_NODE=1 or `node electron/main.cjs`),
// require('electron') returns the binary path string instead of the Electron API object.
const electronApi = require('electron');
if (typeof electronApi === 'string') {
  const env = { ...process.env };
  delete env.ELECTRON_RUN_AS_NODE;

  const child = spawn(electronApi, [path.join(__dirname, '..'), ...process.argv.slice(2)], {
    env,
    stdio: 'inherit',
    windowsHide: false
  });

  child.on('exit', (code) => process.exit(code || 0));
  return;
}

const { app, BrowserWindow, shell } = electronApi;
const http = require('http');

let mainWindow = null;
let devpilotProcess = null;

const FRONTEND_URL = 'http://localhost:5173';
const BACKEND_URL = 'http://127.0.0.1:5000/api/health';

const SPLASH_HTML = `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <style>
    body {
      margin: 0;
      height: 100vh;
      background: radial-gradient(circle at 50% 35%, #111936 0%, #07090e 70%);
      color: #e2e8f0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      user-select: none;
    }
    .logo {
      width: 68px;
      height: 68px;
      border-radius: 18px;
      background: linear-gradient(135deg, #6366f1 0%, #06b6d4 100%);
      display: flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 0 36px rgba(99, 102, 241, 0.45);
      margin-bottom: 24px;
    }
    h1 { margin: 0; font-size: 26px; font-weight: 800; letter-spacing: -0.02em; color: #fff; }
    h1 span { color: #06b6d4; }
    p { margin: 10px 0 28px; font-size: 13px; color: #94a3b8; }
    .loader {
      width: 240px;
      height: 4px;
      background: rgba(255,255,255,0.08);
      border-radius: 99px;
      overflow: hidden;
    }
    .bar {
      width: 45%;
      height: 100%;
      background: linear-gradient(90deg, #6366f1, #06b6d4);
      border-radius: 99px;
      animation: slide 1.2s ease-in-out infinite;
    }
    @keyframes slide {
      0% { transform: translateX(-100%); }
      100% { transform: translateX(260%); }
    }
    #status { margin-top: 14px; font-size: 12px; color: #64748b; font-family: Consolas, monospace; }
  </style>
</head>
<body>
  <div class="logo">
    <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="#ffffff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
      <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
    </svg>
  </div>
  <h1>DevPilot <span>AI</span></h1>
  <p>Enterprise Codebase Intelligence & Autonomous Engineering Platform</p>
  <div class="loader"><div class="bar"></div></div>
  <div id="status">Initializing local servers & Ollama runtime...</div>
</body>
</html>`;

/**
 * Checks if a URL responds cleanly.
 */
function checkServer(url) {
  return new Promise((resolve) => {
    try {
      const req = http.get(url, (res) => {
        res.resume();
        resolve(res.statusCode >= 200 && res.statusCode < 500);
      });
      req.on('error', () => resolve(false));
      req.setTimeout(1500, () => {
        req.destroy();
        resolve(false);
      });
    } catch {
      resolve(false);
    }
  });
}

function updateSplashStatus(msg) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents
      .executeJavaScript(`var el=document.getElementById('status'); if(el) el.innerText=${JSON.stringify(msg)};`)
      .catch(() => {});
  }
}

/**
 * Automatically spawns python run.py if the servers are not already running.
 */
async function ensureServersRunning() {
  const isFrontendUp = await checkServer(FRONTEND_URL);
  const isBackendUp = await checkServer(BACKEND_URL);

  if (isFrontendUp && isBackendUp) {
    console.log('✅ DevPilot full-stack servers already active.');
    return true;
  }

  console.log('🚀 Launching DevPilot full-stack server (python run.py)...');
  updateSplashStatus('Starting Flask backend & Vite studio...');
  const projectRoot = path.join(__dirname, '..');

  devpilotProcess = spawn('python', ['run.py'], {
    cwd: projectRoot,
    shell: true,
    windowsHide: true,
    env: { ...process.env, DEVPILOT_TRUSTED_LOCAL_DEV: '1' }
  });

  devpilotProcess.stdout?.on('data', (data) => {
    console.log(`[DevPilot Core] ${data.toString().trim()}`);
  });

  devpilotProcess.stderr?.on('data', (data) => {
    console.error(`[DevPilot Core Error] ${data.toString().trim()}`);
  });

  // Poll until frontend is live (max 45 seconds)
  const maxRetries = 45;
  for (let i = 0; i < maxRetries; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    updateSplashStatus(`Waiting for local AI workspace (${i + 1}s)...`);
    const feUp = await checkServer(FRONTEND_URL);
    if (feUp) {
      console.log('✅ DevPilot servers are now ready!');
      return true;
    }
  }
  return false;
}

function createWindow() {
  const iconFile = process.platform === 'win32' ? 'icon.ico' : 'icon.png';
  const iconPath = path.join(__dirname, 'assets', iconFile);

  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 1080,
    minHeight: 720,
    backgroundColor: '#07090e',
    title: 'DevPilot AI — Enterprise Codebase Intelligence & Autonomous Engineering Platform',
    icon: fs.existsSync(iconPath) ? iconPath : undefined,
    autoHideMenuBar: true,
    show: true, // Show immediately with splash screen so user gets instant feedback
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true
    }
  });

  // Open external links in default OS browser
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http:') || url.startsWith('https:')) {
      if (!url.includes('localhost:5173') && !url.includes('127.0.0.1:5000')) {
        shell.openExternal(url);
        return { action: 'deny' };
      }
    }
    return { action: 'allow' };
  });

  mainWindow.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(SPLASH_HTML));

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(async () => {
  createWindow();
  const ready = await ensureServersRunning();
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (ready) {
      mainWindow.loadURL(FRONTEND_URL);
    } else {
      updateSplashStatus('❌ Failed to start local servers. Check Python/Node in terminal.');
    }
  }

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  if (devpilotProcess) {
    console.log('🛑 Terminating DevPilot background processes...');
    try {
      if (process.platform === 'win32') {
        spawn('taskkill', ['/pid', devpilotProcess.pid, '/f', '/t']);
      } else {
        devpilotProcess.kill('SIGTERM');
      }
    } catch (e) {
      console.error('Error cleaning up child process:', e);
    }
  }

  if (process.platform !== 'darwin') {
    app.quit();
  }
});
