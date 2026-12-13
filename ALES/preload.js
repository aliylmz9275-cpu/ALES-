const { contextBridge, ipcRenderer } = require('electron')

// ─── SECURITY: ORIGIN VALIDATION ──────────────────────────────────────
// Only expose the Electron bridge to trusted origins.
// - Production: http://localhost:8000 (served by backend)
// - Development: http://localhost:5173 (Vite dev server) or http://localhost:8000
// - NEVER expose to file:// or remote origins
function getTrustedOrigin() {
  try {
    const u = new URL(window.location.href)
    if (u.protocol === 'http:' || u.protocol === 'https:') {
      const isLocalhost = u.hostname === 'localhost' ||
                          u.hostname === '127.0.0.1' ||
                          u.hostname === '[::1]' ||
                          u.hostname === '::1'
      const isAllowedPort = u.port === '8000' || u.port === '5173' || u.port === '3000'
      return isLocalhost && isAllowedPort
    }
    return false
  } catch (e) {
    return false
  }
}

const IS_TRUSTED = getTrustedOrigin()

// ─── SECURE BRIDGE ────────────────────────────────────────────────────
// Only expose safe, non-sensitive operations
if (IS_TRUSTED) {
  contextBridge.exposeInMainWorld('ales', {
    // Window controls (safe)
    close: () => ipcRenderer.send('window-close'),
    minimize: () => ipcRenderer.send('window-minimize'),
    toggleFloat: () => ipcRenderer.send('window-toggle-float'),
    quit: () => ipcRenderer.send('window-quit'),

    // Event listeners (safe)
    onModeChange: (cb) => ipcRenderer.on('mode-change', (_, mode) => cb(mode)),

    // Config: NOTE - This should be removed or restricted in production!
    // API keys should be managed via the backend API with auth, not via Electron IPC
    // Keeping for backward compatibility but logging warning
    saveConfig: (data) => {
      console.warn('[SECURITY] saveConfig called via Electron IPC - API keys should use backend API')
      return ipcRenderer.invoke('save-config', data)
    },
    loadConfig: () => {
      console.warn('[SECURITY] loadConfig called via Electron IPC - API keys should use backend API')
      return ipcRenderer.invoke('load-config')
    },

    // Environment info
    isElectron: true,
    platform: process.platform,
  })
} else {
  // Log blocked attempt in development
  if (!process.env.NODE_ENV || process.env.NODE_ENV === 'development') {
    console.log('[ALES] Bridge blocked for untrusted origin:', window.location.href)
  }
}