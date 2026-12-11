import { afterEach, describe, expect, it, vi } from 'vitest';

describe('ui-store initial sidebar state (F3)', () => {
  const originalWidth = window.innerWidth;

  afterEach(() => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth });
    localStorage.removeItem('my_ai_sidebar_collapsed');
    vi.resetModules();
  });

  async function loadAtWidth(width: number) {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: width });
    vi.resetModules();
    const mod = await import('./ui-store');
    return mod.useUiStore.getState().sidebarCollapsed;
  }

  it('starts collapsed on a phone-width viewport', async () => {
    expect(await loadAtWidth(375)).toBe(true);
  });

  it('starts expanded on a wide viewport', async () => {
    expect(await loadAtWidth(1280)).toBe(false);
  });

  it('starts as the rail on a tablet when nothing was chosen, and keeps a stored choice', async () => {
    localStorage.removeItem('my_ai_sidebar_collapsed');
    expect(await loadAtWidth(820)).toBe(true);
    localStorage.setItem('my_ai_sidebar_collapsed', '0');
    expect(await loadAtWidth(820)).toBe(false);
  });
});

describe('remembered sidebar state', () => {
  const originalWidth = window.innerWidth;
  afterEach(() => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth });
    localStorage.removeItem('my_ai_sidebar_width');
    localStorage.removeItem('my_ai_sidebar_collapsed');
    vi.resetModules();
  });
  async function load(width: number) {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: width });
    vi.resetModules();
    return import('./ui-store');
  }

  it('the width is clamped, written to its key and read back on the next start', async () => {
    const a = await load(1280);
    a.useUiStore.getState().setSidebarWidth(5000);
    expect(a.useUiStore.getState().sidebarWidth).toBe(a.SIDEBAR_MAX_WIDTH);
    a.useUiStore.getState().setSidebarWidth(10);
    expect(a.useUiStore.getState().sidebarWidth).toBe(a.SIDEBAR_MIN_WIDTH);
    a.useUiStore.getState().setSidebarWidth(320);
    expect(localStorage.getItem('my_ai_sidebar_width')).toBe('320');
    const b = await load(1280);
    expect(b.useUiStore.getState().sidebarWidth).toBe(320);
  });

  it('on a phone a width is not set or written (the drawer has a fixed width)', async () => {
    const m = await load(375);
    m.useUiStore.getState().setSidebarWidth(400);
    expect(m.useUiStore.getState().sidebarWidth).toBe(m.SIDEBAR_DEFAULT_WIDTH);
    expect(localStorage.getItem('my_ai_sidebar_width')).toBeNull();
  });

  it('a junk stored width falls back to the default', async () => {
    localStorage.setItem('my_ai_sidebar_width', 'abc');
    const m = await load(1280);
    expect(m.useUiStore.getState().sidebarWidth).toBe(m.SIDEBAR_DEFAULT_WIDTH);
  });

  it('collapsing on a wide screen is remembered; expanding too', async () => {
    const a = await load(1280);
    a.useUiStore.getState().setSidebarCollapsed(true);
    expect(localStorage.getItem('my_ai_sidebar_collapsed')).toBe('1');
    expect((await load(1280)).useUiStore.getState().sidebarCollapsed).toBe(true);
    const b = await load(1280);
    b.useUiStore.getState().toggleSidebar();
    expect(localStorage.getItem('my_ai_sidebar_collapsed')).toBe('0');
    expect((await load(1280)).useUiStore.getState().sidebarCollapsed).toBe(false);
  });

  it('on a phone the drawer starts closed whatever is stored, and opening it is not remembered', async () => {
    localStorage.setItem('my_ai_sidebar_collapsed', '0');
    const m = await load(375);
    expect(m.useUiStore.getState().sidebarCollapsed).toBe(true);
    m.useUiStore.getState().setSidebarCollapsed(false);
    expect(localStorage.getItem('my_ai_sidebar_collapsed')).toBe('0');
    m.useUiStore.getState().setSidebarCollapsed(true);
    expect(localStorage.getItem('my_ai_sidebar_collapsed')).toBe('0'); // still the desktop choice
  });
});

describe('ui-store file requests', () => {
  it('openArtifact opens the drawer and records the path until it is cleared', async () => {
    const { useUiStore } = await import('./ui-store');
    useUiStore.setState({ artifactsOpen: false, requestedArtifactPath: null });
    useUiStore.getState().openArtifact('notes/hello.md');
    expect(useUiStore.getState()).toMatchObject({
      artifactsOpen: true,
      requestedArtifactPath: 'notes/hello.md',
    });
    useUiStore.getState().clearRequestedArtifact();
    expect(useUiStore.getState().requestedArtifactPath).toBeNull();
    expect(useUiStore.getState().artifactsOpen).toBe(true);
  });

  it('closing the drawer drops a request that was never answered', async () => {
    const { useUiStore } = await import('./ui-store');
    useUiStore.getState().openArtifact('late.md');
    useUiStore.getState().setArtifactsOpen(false);
    expect(useUiStore.getState().requestedArtifactPath).toBeNull();
    useUiStore.getState().openArtifact('late.md');
    useUiStore.getState().toggleArtifacts();
    expect(useUiStore.getState().requestedArtifactPath).toBeNull();
  });
});

describe('panel mode (glass)', () => {
  afterEach(() => {
    localStorage.clear();
    vi.resetModules();
  });

  async function load() {
    vi.resetModules();
    return (await import('./ui-store')).useUiStore;
  }

  it('defaults to auto, also for an unknown stored value', async () => {
    expect((await load()).getState().glassMode).toBe('auto');
    localStorage.setItem('my_ai_glass_mode', 'purple');
    expect((await load()).getState().glassMode).toBe('auto');
  });

  it('reads and remembers the choice under the device key', async () => {
    localStorage.setItem('my_ai_glass_mode', 'solid');
    const store = await load();
    expect(store.getState().glassMode).toBe('solid');
    store.getState().setGlassMode('frosted');
    expect(store.getState().glassMode).toBe('frosted');
    expect(localStorage.getItem('my_ai_glass_mode')).toBe('frosted');
  });
});
