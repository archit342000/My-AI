import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { Icon } from '../../components/icons/Icon';
import { Button, IconButton, pushModal, TickRule } from '@archit342000/console-react';
import { resetSaveLight } from '../../lib/save-light';
import { useIsAdmin } from '../../state/user-store';
import { PartHeadContext } from './PartHeadContext';
import { SavedLight } from './SavedLight';
import { SubScreenContext, type SubScreen } from './SubScreenContext';
import { SettingsPartsList } from './SettingsPartsList';
import { useLeaveGuard } from './useLeaveGuard';
import { useProviderRoute } from './useProviderRoute';
import { AgentsSection } from './sections/AgentsSection';
import { ChatSection } from './sections/ChatSection';
import { DevicesSection } from './sections/DevicesSection';
import { MemorySection } from './sections/MemorySection';
import { ModelsSection } from './sections/ModelsSection';
import { PersonasSection } from './sections/PersonasSection';
import { ProvidersSection } from './sections/ProvidersSection';
import { SkillsSection } from './sections/SkillsSection';
import { SystemSection } from './sections/SystemSection';
import {
  SETTINGS_LIST,
  SETTINGS_SECTIONS,
  searchWithSection,
  viewFromSearch,
  type SettingsSectionId,
} from './settings-nav';

const SECTION: Record<SettingsSectionId, () => React.ReactNode> = {
  chat: () => <ChatSection />,
  models: () => <ModelsSection />,
  providers: () => <ProvidersSection />,
  personas: () => <PersonasSection />,
  skills: () => <SkillsSection />,
  memory: () => <MemorySection />,
  devices: () => <DevicesSection />,
  agents: () => <AgentsSection />,
  system: () => <SystemSection />,
};

const HELP = 'Changes are kept straight away. Only a new or edited list item needs Save.';

/** What the history step that opened a part from the list carries, so Back can return by history. */
type FromList = { settingsFromList?: boolean } | null;

/**
 * The settings page itself. On a computer: the list of parts beside one column of every part. On a phone:
 * the list of parts, or one part alone with its name in the top bar and Back to the list. The address says
 * which (`?settings=list` or `?settings=<part>`), so Back and a reload land in the right place.
 */
export function SettingsFrame() {
  const isAdmin = useIsAdmin();
  const navigate = useNavigate();
  const location = useLocation();
  const guard = useLeaveGuard();
  const phone = guard.phone;
  const providerRoute = useProviderRoute();
  const inProvider = providerRoute.level.provider !== null || providerRoute.level.form !== null;
  // What the open part asks the phone's top bar to show instead of its own name (a provider's name and Edit).
  const { head } = useContext(PartHeadContext);
  const view = viewFromSearch(location.search) ?? 'chat';
  const asked: SettingsSectionId = view === SETTINGS_LIST ? 'chat' : view;
  // Agent, model and browser settings are process-wide: the server refuses them for anyone but the admin.
  const sections = SETTINGS_SECTIONS.filter((s) => isAdmin || !s.admin);
  const wanted = sections.some((s) => s.id === asked) ? asked : 'chat';
  const onList = phone && view === SETTINGS_LIST;
  const partLabel = SETTINGS_SECTIONS.find((s) => s.id === wanted)?.label ?? 'Settings';
  const [current, setCurrent] = useState<SettingsSectionId>(wanted);
  // A screen of its own inside the open part (a phone): it names the top bar and takes over Back.
  const [sub, setSub] = useState<SubScreen | null>(null);
  const registry = useMemo(() => ({ register: setSub }), []);
  const content = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLDivElement>(null);
  const nav = useRef<HTMLElement>(null);
  // Where a jump to an asked-for part landed: while the column rests there, that part keeps the
  // highlight (the last part is too short to reach the top by itself). Null once the person scrolls.
  const landed = useRef<number | null>(null);
  // A move that has started: a second one (a double Escape) is ignored until the address changes.
  const moving = useRef(false);
  useEffect(() => {
    moving.current = false;
  }, [location.key]);

  const close = () => {
    const state = location.state as { settingsOpened?: boolean; settingsFromList?: boolean } | null;
    // Back over the step that opened the page; a page reached by its address just drops the value. A part
    // opened from the phone's list has that list behind it, not the page: the value is dropped instead.
    if (state?.settingsOpened && !state.settingsFromList) navigate(-1);
    else
      navigate(
        { pathname: location.pathname, search: searchWithSection(location.search, null) },
        { replace: true },
      );
  };
  /** From a part to the list: back over the step that opened it, or by replacing the address. */
  const toList = () => {
    if ((location.state as FromList)?.settingsFromList) navigate(-1);
    else
      navigate(
        { pathname: location.pathname, search: searchWithSection(location.search, SETTINGS_LIST) },
        { replace: true, state: location.state },
      );
  };
  /** Every way out goes through the leave guard, and only one starts at a time. */
  const goBack = () => {
    // A sub-screen's own back asks through the guard when its form is changed.
    if (sub) {
      sub.onBack();
      return;
    }
    if (moving.current) return;
    guard.leave(() => {
      moving.current = true;
      // A move the router's blocker holds back never changes the address: let the next one through soon.
      window.setTimeout(() => (moving.current = false), 300);
      // Inside a provider (its page or a form) Back goes up one level before it goes to the list of parts.
      if (phone && !onList) {
        if (wanted === 'providers' && inProvider) providerRoute.up();
        else toList();
      } else close();
    });
  };
  const backRef = useRef(goBack);
  backRef.current = goBack;

  // Settings is a full-screen page (rule book Part 11): the panels beside it step aside while it is open.
  useEffect(() => {
    document.documentElement.dataset.settings = 'open';
    return () => {
      delete document.documentElement.dataset.settings;
    };
  }, []);

  useEffect(() => {
    resetSaveLight();
    // Focus moves into the page (so Tab starts at Back) without ringing a button nobody pressed.
    page.current?.focus();
    // Escape goes back one step (a part to the list, the list to the page beneath), after anything
    // open on top of it has closed. The page adds no history step of its own.
    return pushModal(() => backRef.current(), { back: false });
  }, []);

  /** Brings a part to the top of the column; the first part goes to the very top, so the help line shows. */
  const firstId = sections[0]?.id;
  const scrollToPart = useCallback(
    (id: SettingsSectionId, target: HTMLElement | null | undefined) => {
      if (id === firstId) content.current?.scrollTo?.({ top: 0 });
      else target?.scrollIntoView?.({ block: 'start' });
    },
    [firstId],
  );

  // Bring the part the address names into view (on opening, and when the list or a link asks for one).
  useEffect(() => {
    if (phone) return undefined;
    const target = content.current?.querySelector<HTMLElement>(`[data-section="${wanted}"]`);
    if (!target) return undefined;
    setCurrent(wanted);
    const jump = () => {
      scrollToPart(wanted, target);
      landed.current = content.current?.scrollTop ?? null;
    };
    jump();
    // The parts fill in as their data arrives, which moves everything below them: until the person
    // scrolls, keep the part that was asked for in place.
    const column = content.current?.firstElementChild;
    if (!column || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      if (landed.current !== null) jump();
    });
    observer.observe(column);
    return () => observer.disconnect();
  }, [wanted, phone, scrollToPart]);

  // The list follows the scrolling: the part nearest the top of the column is the current one.
  function onScroll() {
    const box = content.current;
    if (!box || phone) return;
    if (landed.current !== null && Math.abs(box.scrollTop - landed.current) < 4) return;
    landed.current = null;
    const top = box.getBoundingClientRect().top;
    const parts = Array.from(box.querySelectorAll<HTMLElement>('[data-section]'));
    // Above the first part (the help line is there) the first part is the one being read.
    let nearest = (parts[0]?.dataset.section as SettingsSectionId | undefined) ?? null;
    for (const el of parts) {
      if (el.getBoundingClientRect().top - top <= 80)
        nearest = el.dataset.section as SettingsSectionId;
    }
    // At the very end the last part is the one being read, however short it is.
    if (box.scrollTop + box.clientHeight >= box.scrollHeight - 2) {
      nearest =
        (parts[parts.length - 1]?.dataset.section as SettingsSectionId | undefined) ?? nearest;
    }
    if (nearest && nearest !== current) setCurrent(nearest);
  }

  // The list of parts beside the column scrolls with it: keep the current one in view.
  useEffect(() => {
    if (phone) return;
    nav.current
      ?.querySelector('[aria-current="true"]')
      ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
  }, [current, phone]);

  /** A click in the list beside the column (a computer). */
  function go(id: SettingsSectionId) {
    if (id === wanted) {
      // Already the one in the address: scroll back to it all the same.
      scrollToPart(id, content.current?.querySelector<HTMLElement>(`[data-section="${id}"]`));
      landed.current = content.current?.scrollTop ?? null;
      setCurrent(id);
      return;
    }
    navigate(
      { pathname: location.pathname, search: searchWithSection(location.search, id) },
      { replace: true, state: location.state },
    );
  }

  /** A row in the phone's list: the part opens as a screen of its own, one step over the list. */
  function openPart(id: SettingsSectionId) {
    navigate(
      { pathname: location.pathname, search: searchWithSection(location.search, id) },
      { state: { ...(location.state as object | null), settingsFromList: true } },
    );
  }

  return (
    <SubScreenContext.Provider value={registry}>
      <div ref={page} className="setpage" role="region" aria-label="Settings" tabIndex={-1}>
        <header className="set-head">
          {phone ? (
            <Button variant="ghost" className="set-head__back" aria-label="Back" onClick={goBack}>
              <Icon name="chevron-left" size={20} />
            </Button>
          ) : (
            <Button variant="ghost" className="set-head__back" onClick={goBack}>
              <Icon name="chevron-left" size={18} />
              Back
            </Button>
          )}
          <h1 className="set-head__title">
            {sub?.title ?? (phone && !onList ? (head?.title ?? partLabel) : 'Settings')}
          </h1>
          {phone && !onList && !sub && head?.action ? (
            <IconButton
              icon={head.action.icon}
              label={head.action.label}
              disabled={head.action.disabled}
              onClick={head.action.onPress}
            />
          ) : null}
          {phone && !onList && !sub && head?.action ? null : <SavedLight />}
        </header>
        {phone ? null : <TickRule className="set-rule" />}
        {phone ? (
          onList ? (
            <div key="list" className="set-content set-list">
              <p className="ui-hint set-help">{HELP}</p>
              <SettingsPartsList sections={sections} onOpen={openPart} />
            </div>
          ) : (
            <div
              key={wanted}
              className={sub ? 'set-content set-part set-part--sub' : 'set-content set-part'}
            >
              <div className="set-col">{SECTION[wanted]()}</div>
            </div>
          )
        ) : (
          <div className="set-body">
            <nav ref={nav} className="set-nav" aria-label="Settings sections">
              {sections.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  className="set-nav__item"
                  aria-current={current === s.id ? 'true' : undefined}
                  onClick={() => go(s.id)}
                >
                  <Icon name={s.icon} size={18} />
                  <span>{s.label}</span>
                </button>
              ))}
            </nav>
            <div ref={content} className="set-content" onScroll={onScroll}>
              <div className="set-col">
                <p className="ui-hint set-help">{HELP}</p>
                {sections.map((s) => (
                  <div key={s.id}>{SECTION[s.id]()}</div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </SubScreenContext.Provider>
  );
}
