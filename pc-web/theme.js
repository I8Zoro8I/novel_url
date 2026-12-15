// 在样式表加载前应用外观，手动偏好仅保存在当前设备。
'use strict'
const appearance = (() => {
  const root = document.documentElement
  const system = matchMedia('(prefers-color-scheme: dark)')
  const native = window.Native
  let mode = 'system'
  try {
    const saved = localStorage.getItem('theme')
    if (saved === 'light' || saved === 'dark') mode = saved
  } catch {}

  function apply() {
    const systemDark = native && typeof native.systemDark === 'function' ? native.systemDark() : system.matches
    root.dataset.theme = mode === 'system' ? (systemDark ? 'dark' : 'light') : mode
    document.querySelector('meta[name="color-scheme"]').content = root.dataset.theme
  }
  function syncNative() {
    if (native && typeof native.applyAppearance === 'function') native.applyAppearance(mode)
  }
  function refresh() {
    apply()
    syncNative()
  }
  apply()
  document.addEventListener('DOMContentLoaded', refresh, {once: true})
  if (system.addEventListener) system.addEventListener('change', refresh)
  else system.addListener(refresh)
  window.systemAppearanceChanged = refresh

  return {
    get mode() { return mode },
    set(modeChoice) {
      if (!['system','light','dark'].includes(modeChoice)) return
      mode = modeChoice
      try {
        if (mode === 'system') localStorage.removeItem('theme')
        else localStorage.setItem('theme', mode)
      } catch {}
      refresh()
    }
  }
})()
