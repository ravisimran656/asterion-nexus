'use strict';

/**
 * Asterion Nexus mobile web client.
 * All authority and business-rule decisions are performed by the REST server.
 * DOM is constructed with text nodes, never injected markup from server data.
 */
const app = document.getElementById('app');
const routes = {
  dashboard: {
    title: 'Overview',
    icon: '⌂',
    short: 'Workspace',
    description: 'Current operational activity and permitted performance indicators.',
  },
  knowledge: {
    title: 'Knowledge governance',
    icon: 'K',
    short: 'Knowledge',
    description:
      'Manage contributions, regional adaptations, procedure revisions and project guidance.',
  },
  assignments: {
    title: 'Specialist coordination',
    icon: 'S',
    short: 'Specialists',
    description:
      'Assess expertise and certifications, reserve specialists and record client acceptance.',
  },
  inspections: {
    title: 'Inspection evidence',
    icon: 'I',
    short: 'Inspections',
    description:
      'Capture signed field evidence, synchronise offline submissions and reconcile revisions.',
  },
  authority: {
    title: 'Identity & authority',
    icon: 'A',
    short: 'Authority',
    description:
      'Review project memberships, source records, access grants and client restrictions.',
  },
  reporting: {
    title: 'Reuse & reporting',
    icon: 'R',
    short: 'Reporting',
    description:
      'Track authorised knowledge reuse and publish disclosure-controlled metric snapshots.',
  },
  search: {
    title: 'Resource & expert search',
    icon: 'Q',
    short: 'Search',
    description:
      'Discover engineering resources and specialist expertise within your access permissions.',
  },
};
const domainKeys = ['knowledge', 'assignments', 'inspections', 'authority', 'reporting'];
const state = {
  token: sessionStorage.getItem('nexus.token') || '',
  user: null,
  route: 'dashboard',
  actions: [],
  page: null,
  generation: 0,
  cache: new Map(),
  pending: false,
  action: null,
  result: null,
  filter: '',
};
let rootMain, mainInner, noticeArea, pageTitle, queuePanel, actionForm, rowContainer;

function node(tag, props = {}, ...children) {
  const elem = document.createElement(tag);
  Object.entries(props).forEach(([key, value]) => {
    if (value === undefined || value === null || value === false) return;
    if (key === 'class') elem.className = value;
    else if (key === 'text') elem.textContent = value;
    else if (key === 'on')
      Object.entries(value).forEach(([event, handler]) => elem.addEventListener(event, handler));
    else if (
      key === 'checked' ||
      key === 'disabled' ||
      key === 'required' ||
      key === 'multiple' ||
      key === 'hidden'
    )
      elem[key] = Boolean(value);
    else if (key === 'value') elem.value = value;
    else elem.setAttribute(key, value === true ? '' : String(value));
  });
  function add(child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) child.forEach(add);
    else if (child instanceof Node) elem.appendChild(child);
    else elem.appendChild(document.createTextNode(String(child)));
  }
  children.forEach(add);
  return elem;
}
function titleCase(v) {
  return String(v ?? '')
    .replace(/[_-]+/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/^./, (c) => c.toUpperCase());
}
function asText(val) {
  if (val === null || val === undefined || val === '') return '—';
  if (typeof val === 'boolean') return val ? 'Yes' : 'No';
  if (Array.isArray(val)) return val.map(asText).join(', ') || '—';
  if (typeof val === 'object') return JSON.stringify(val);
  return String(val);
}
function errorText(error) {
  if (!error) return 'The request could not be completed.';
  if (typeof error === 'string') return error;
  return error.message || 'The request could not be completed.';
}
const idFor = (prefix, key) => prefix + '-' + String(key).replace(/[^a-zA-Z0-9_-]/g, '-');
function brand() {
  return node(
    'div',
    { class: 'brand-lockup' },
    node(
      'span',
      { class: 'brand-mark', 'aria-hidden': 'true' },
      node('span'),
      node('span'),
      node('span'),
    ),
    node('strong', {}, 'Asterion ', node('span', {}, 'Nexus')),
  );
}
function navIcon(key) {
  return node('span', { class: 'nav-symbol', 'aria-hidden': 'true' }, routes[key]?.icon || '•');
}
function button(label, kind = 'secondary', onClick) {
  return node(
    'button',
    { class: `btn btn-${kind}`, type: 'button', on: onClick ? { click: onClick } : {} },
    label,
  );
}
function labelField(id, label, control, hint, required = false) {
  const wrapper = node('div', { class: 'field' });
  wrapper.append(
    node(
      'label',
      { for: id },
      label,
      required ? node('span', { class: 'required', 'aria-label': ' required' }, ' *') : null,
    ),
    control,
  );
  if (hint) {
    const helpId = id + '-help';
    control.setAttribute('aria-describedby', helpId);
    wrapper.append(node('small', { id: helpId, class: 'help' }, hint));
  }
  return wrapper;
}
function messageBox(message, kind = 'success') {
  return node(
    'div',
    {
      class: 'notice' + (kind === 'success' ? '' : ` ${kind}`),
      role: kind === 'error' ? 'alert' : 'status',
    },
    message,
  );
}
function cardHeader(title, subtitle, extra) {
  return node(
    'header',
    { class: 'card-head' },
    node('div', {}, node('h2', {}, title), subtitle ? node('p', {}, subtitle) : null),
    extra || null,
  );
}
function prettyDate(value) {
  if (!value) return '';
  const s = String(value);
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) {
    const d = new Date(s.length === 10 ? s + 'T00:00:00Z' : s);
    if (!Number.isNaN(d.getTime()))
      return new Intl.DateTimeFormat('en-GB', {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      }).format(d);
  }
  return s;
}
function badge(v) {
  const s = String(v ?? '');
  const tone =
    /^(approved|active|valid|accepted|published|ready|confirmed|synced|completed|released|resolved|held|verified|allowed|success)$/i.test(
      s,
    )
      ? ' good'
      : /invalid|conflict|withdrawn|denied|rejected|revoked|restricted|expired|blocked/i.test(s)
        ? ' bad'
        : /pending|draft|review|stale|masked|withheld|suspended|submitted|hold|provisional/i.test(s)
          ? ' warn'
          : '';
  return node('span', { class: 'badge' + tone }, titleCase(s));
}

class ApiError extends Error {
  constructor(message, status = 0, details = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.details = details;
  }
}
async function request(path, options = {}) {
  const headers = {
    Accept: 'application/json',
    ...(options.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
  };
  if (state.token) headers.Authorization = 'Bearer ' + state.token;
  let response;
  try {
    response = await fetch(path, {
      method: options.method || 'GET',
      headers,
      cache: 'no-store',
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    setConnection(false);
    throw new ApiError('Could not connect to the server. Check your connection and try again.');
  }
  setConnection(true);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new ApiError('The server returned an unexpected response.', response.status);
  }
  if (!response.ok) {
    if (response.status === 401 && state.user && path !== '/api/login') {
      clearSession();
      renderLogin('Your session has ended. Please sign in again.');
    }
    const message =
      typeof result.error === 'string' ? result.error : result.message || 'The request failed.';
    throw new ApiError(message, response.status, result.details);
  }
  return result;
}
function clearSession() {
  state.token = '';
  state.user = null;
  state.cache.clear();
  state.generation++;
  state.pending = false;
  ['nexus.token', 'nexus.user', 'nexus.syncform'].forEach((key) => sessionStorage.removeItem(key));
}
/**
 * Offline restore. Only the identity and the inspection form with its choices are
 * kept, and only for this browser session. Findings are never written to storage here.
 */
function rememberForOffline(route, data) {
  try {
    sessionStorage.setItem('nexus.user', JSON.stringify(state.user));
    if (route === 'inspections')
      sessionStorage.setItem(
        'nexus.syncform',
        JSON.stringify((data.actions || []).filter((a) => a.key === 'sync')),
      );
  } catch {
    /* storage is an optional convenience */
  }
}
function recall(key) {
  try {
    return JSON.parse(sessionStorage.getItem(key));
  } catch {
    return null;
  }
}
function setConnection(online = navigator.onLine) {
  document.querySelectorAll('[data-connection]').forEach((elem) => {
    elem.textContent = online ? 'Connected' : 'Offline';
    elem.classList.toggle('offline', !online);
    elem.setAttribute('title', online ? 'Server connection available' : 'Connection unavailable');
  });
}
window.addEventListener('online', () => setConnection(true));
window.addEventListener('offline', () => setConnection(false));

function renderLogin(initialError = '') {
  const chooser = node(
    'select',
    { id: 'demo-role' },
    node('option', { value: '' }, 'Select a role'),
  );
  const username = node('input', {
    id: 'login-username',
    name: 'username',
    type: 'text',
    autocomplete: 'username',
    required: true,
    autocapitalize: 'none',
    spellcheck: 'false',
  });
  const password = node('input', {
    id: 'login-password',
    name: 'password',
    type: 'password',
    autocomplete: 'current-password',
    required: true,
  });
  const err = node('div', { 'aria-live': 'polite' });
  if (initialError) err.append(messageBox(initialError, 'error'));
  const signIn = node('button', { class: 'btn btn-primary btn-full', type: 'submit' }, 'Sign in');
  const demo = node(
    'aside',
    { class: 'demo' },
    node('span', { class: 'demo-label' }, 'Demonstration accounts'),
    node(
      'p',
      {},
      'Select a predefined role to explore its permissions. The credentials are fictional and for assessment/testing only.',
    ),
    labelField('demo-role', 'Choose a role', chooser),
  );
  chooser.addEventListener('change', () => {
    if (chooser.value) {
      username.value = chooser.value;
      password.value = chooser.dataset.password || '';
    }
  });
  const form = node(
    'form',
    {
      class: 'form-stack',
      on: {
        submit: async (event) => {
          event.preventDefault();
          err.replaceChildren();
          signIn.disabled = true;
          signIn.textContent = 'Signing in…';
          try {
            const result = await request('/api/login', {
              method: 'POST',
              body: { username: username.value.trim(), password: password.value },
            });
            state.token = result.token;
            state.user = result.user;
            if (!state.token || !state.user) throw new Error('Invalid sign-in response.');
            sessionStorage.setItem('nexus.token', state.token);
            if (!location.hash.startsWith('#/')) history.replaceState(null, '', '#/dashboard');
            renderShell();
            await navigate(readRoute());
          } catch (e) {
            err.replaceChildren(messageBox(errorText(e), 'error'));
            signIn.disabled = false;
            signIn.textContent = 'Sign in';
          }
        },
      },
    },
    labelField('login-username', 'Username', username, null, true),
    labelField('login-password', 'Password', password, null, true),
    err,
    signIn,
  );
  const story = node(
    'section',
    { class: 'login-story' },
    brand(),
    node(
      'div',
      {},
      node('h1', {}, 'Engineering knowledge, expertly connected.'),
      node(
        'p',
        {},
        'A shared workspace for trusted guidance, specialist allocation and immutable inspection evidence across engineering projects.',
      ),
    ),
    node(
      'ul',
      {},
      [
        'Governance with traceable procedure editions',
        'Specialist expertise with verified authority',
        'Inspection evidence with protected signatures',
      ].map((item) => node('li', {}, item)),
    ),
  );
  const content = node(
    'main',
    { id: 'main', class: 'login-content', tabindex: '-1' },
    node(
      'section',
      { class: 'login-form', 'aria-labelledby': 'signin-title' },
      node(
        'div',
        { class: 'intro' },
        node('h2', { id: 'signin-title' }, 'Welcome to Nexus'),
        node('p', { class: 'muted' }, 'Sign in with your workspace identity.'),
      ),
      form,
      demo,
    ),
  );
  app.replaceChildren(node('div', { class: 'login' }, story, content));
  request('/api/demo-users')
    .then((result) => {
      const users = Array.isArray(result) ? result : result.users || [];
      chooser.dataset.password = result.password || 'NexusDemo2026!';
      for (const u of users)
        chooser.append(
          node('option', { value: u.username }, titleCase(u.role) + ' — ' + (u.name || u.username)),
        );
      if (!users.length)
        demo.append(node('p', {}, 'No demonstration accounts are currently available.'));
    })
    .catch(() =>
      demo.append(
        node(
          'p',
          {},
          'Demo accounts could not be loaded. Sign in with known credentials when connected.',
        ),
      ),
    );
}

function readRoute() {
  const name = location.hash.replace(/^#\/?/, '').split('?')[0];
  return routes[name] ? name : 'dashboard';
}
window.addEventListener('hashchange', () => {
  if (state.user && location.hash !== '#main') navigate(readRoute());
});
const profileInitials = (name) =>
  String(name || 'Nexus')
    .split(/\s+/)
    .slice(0, 2)
    .map((x) => x[0])
    .join('')
    .toUpperCase();
function renderShell() {
  const nav = node(
    'nav',
    { class: 'nav-list', 'aria-label': 'Main navigation' },
    Object.entries(routes).map(([key, route]) =>
      node(
        'a',
        { href: '#/' + key, class: 'nav-link', 'data-route': key },
        navIcon(key),
        route.title,
      ),
    ),
  );
  const sidebar = node(
    'aside',
    { class: 'sidebar', id: 'sidebar' },
    node('div', {}, brand(), node('p', { class: 'nav-title' }, 'Workspace navigation'), nav),
    node(
      'div',
      { class: 'sidebar-bottom' },
      node('strong', {}, 'Asterion Nexus'),
      node('span', {}, 'Engineering collaboration'),
    ),
  );
  const menuBtn = button('Menu', 'secondary', () => {
    const opened = sidebar.classList.toggle('open');
    menuBtn.setAttribute('aria-expanded', String(opened));
    menuBtn.textContent = opened ? 'Close' : 'Menu';
  });
  menuBtn.classList.add('mobile-menu-btn');
  menuBtn.setAttribute('aria-controls', 'sidebar');
  menuBtn.setAttribute('aria-expanded', 'false');
  const signOut = button('Sign out', 'secondary', async () => {
    signOut.disabled = true;
    try {
      await request('/api/logout', { method: 'POST', body: {} });
    } catch {
      /* local session always clears */
    }
    clearSession();
    renderLogin();
  });
  signOut.classList.add('sign-out');
  const name = state.user.name || state.user.username || 'Workspace member';
  const topbar = node(
    'header',
    { class: 'topbar' },
    node(
      'div',
      { class: 'topbar-context' },
      node('span', {}, 'Workspace'),
      node('span', { 'aria-hidden': 'true' }, '/'),
      node('span', { class: 'breadcrumb-current', id: 'breadcrumb' }, routes[state.route].title),
    ),
    node('div', { class: 'mobile-brand' }, brand()),
    menuBtn,
    node(
      'div',
      { class: 'topbar-tools' },
      node(
        'span',
        { class: 'connection', 'data-connection': '', 'aria-live': 'polite' },
        'Connected',
      ),
      node(
        'div',
        { class: 'user-profile' },
        node('span', { class: 'avatar', 'aria-hidden': 'true' }, profileInitials(name)),
        node(
          'div',
          { class: 'user-meta' },
          node('span', { class: 'user-name' }, name),
          node('span', { class: 'user-role' }, titleCase(state.user.role)),
        ),
      ),
      signOut,
    ),
  );
  mainInner = node('div', { class: 'main-inner' });
  rootMain = node('main', { id: 'main', class: 'main', tabindex: '-1' }, mainInner);
  app.replaceChildren(node('div', { class: 'shell' }, sidebar, topbar, rootMain));
  setConnection(navigator.onLine);
}
function pageIntro(route, title) {
  pageTitle = node('h1', { id: 'page-title', tabindex: '-1' }, title || routes[route].title);
  const intro = node(
    'header',
    { class: 'page-intro' },
    node('div', {}, pageTitle, node('p', {}, routes[route].description)),
  );
  if (route !== 'search')
    intro.append(button('Refresh', 'secondary', () => navigate(route, { keepAction: true })));
  return intro;
}
function showNotice(msg, kind = 'success') {
  if (!noticeArea) return;
  noticeArea.replaceChildren(messageBox(msg, kind));
}
function workflowResultKind(answer) {
  const result = answer?.data;
  if (result?.allowed === false) return 'warning';
  if (/review_required|withheld|held|denied|rejected/i.test(String(result?.status ?? '')))
    return 'warning';
  return 'success';
}
function makeContent(route, title) {
  noticeArea = node('div', { id: 'page-notice', 'aria-live': 'polite' });
  mainInner.replaceChildren(pageIntro(route, title), noticeArea);
  mainInner.setAttribute('aria-labelledby', 'page-title');
}
async function navigate(route, { keepAction = false } = {}) {
  if (!state.user || !routes[route]) return;
  const oldRoute = state.route;
  const oldAction = keepAction ? state.action : null;
  if (oldRoute !== route) {
    state.filter = '';
    state.result = null;
  }
  state.route = route;
  state.action = oldAction;
  state.page = null;
  state.actions = [];
  const gen = ++state.generation;
  document.title = routes[route].title + ' | Asterion Nexus';
  document.querySelectorAll('[data-route]').forEach((a) => {
    if (a.dataset.route === route) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  const crumb = document.getElementById('breadcrumb');
  if (crumb) crumb.textContent = routes[route].title;
  document.getElementById('sidebar')?.classList.remove('open');
  const menu = document.querySelector('.mobile-menu-btn');
  if (menu) {
    menu.setAttribute('aria-expanded', 'false');
    menu.textContent = 'Menu';
  }
  makeContent(route);
  if (route === 'search') {
    renderSearch();
    return;
  }
  const progress = node(
    'p',
    { class: 'skeleton', role: 'status' },
    'Loading secure workspace data…',
  );
  mainInner.append(progress);
  try {
    const data = await request('/api/' + route);
    if (gen !== state.generation || !state.user) return;
    state.page = data;
    state.cache.set(route, data);
    rememberForOffline(route, data);
    makeContent(route, data.title);
    if (route === 'dashboard') renderDashboard(data);
    else renderDomain(data);
    if (oldRoute !== route) pageTitle.focus({ preventScroll: true });
  } catch (e) {
    if (gen !== state.generation || !state.user) return;
    makeContent(route);
    const offlineForm = route === 'inspections' && !e.status ? recall('nexus.syncform') : null;
    if (offlineForm?.length) {
      state.page = { title: routes[route].title, sections: [], actions: offlineForm };
      showNotice(
        'Offline mode: previously loaded inspection form is available. Save drafts locally and reconnect to synchronise. Secure records are not shown.',
        'warning',
      );
      renderDomain(state.page);
    } else {
      mainInner.append(
        node(
          'section',
          { class: 'card card-pad error-retry' },
          messageBox(errorText(e), 'error'),
          button('Try again', 'secondary', () => navigate(route, { keepAction: true })),
        ),
      );
      if (route === 'inspections') {
        queuePanel = queueView();
        mainInner.append(queuePanel);
      }
    }
  }
}

function renderDashboard(data) {
  const userName = String(state.user.name || state.user.username || '').split(' ')[0];
  const hero = node(
    'section',
    { class: 'overview-hero' },
    node(
      'div',
      {},
      node('h2', {}, 'Welcome, ' + userName),
      node(
        'p',
        {},
        'Access permitted engineering resources, people and decisions from a single workspace. Choose an operational area to continue.',
      ),
    ),
    node('a', { class: 'btn hero-link', href: '#/search' }, 'Find resources & experts'),
  );
  mainInner.append(hero);
  const metrics = Array.isArray(data.metrics)
    ? data.metrics
    : Object.entries(data.metrics || {}).map(([label, value]) => ({
        label: titleCase(label),
        value,
      }));
  const metricSection = node(
    'section',
    { 'aria-labelledby': 'metrics-title' },
    node(
      'div',
      { class: 'section-title' },
      node('h2', { id: 'metrics-title' }, 'Workspace indicators'),
    ),
  );
  if (metrics.length) {
    metricSection.append(
      node(
        'div',
        { class: 'metrics' },
        metrics.map((m) =>
          node(
            'article',
            { class: 'card metric-card' + (m.masked ? ' masked' : '') },
            node('p', { class: 'metric-label' }, m.label || m.name || 'Indicator'),
            node('p', { class: 'metric-value' }, m.masked ? 'Withheld' : asText(m.value)),
            m.masked
              ? node('p', { class: 'metric-foot' }, 'Protected by disclosure policy')
              : m.detail
                ? node('p', { class: 'metric-foot' }, m.detail)
                : null,
          ),
        ),
      ),
    );
  } else
    metricSection.append(
      node('div', { class: 'card empty' }, 'No indicators are available for your role.'),
    );
  mainInner.append(metricSection);
  const available = node(
    'section',
    { class: 'card' },
    cardHeader(
      'Operational areas',
      'Select a component to see your available records and actions.',
    ),
    node(
      'div',
      { class: 'card-pad domain-grid' },
      domainKeys.map((key) =>
        node(
          'a',
          { class: 'domain-link', href: '#/' + key },
          navIcon(key),
          node(
            'span',
            {},
            node('strong', {}, routes[key].title),
            node('small', {}, routes[key].description),
          ),
        ),
      ),
    ),
  );
  const activities = Array.isArray(data.activities) ? data.activities : [];
  const recent = node(
    'section',
    { class: 'card' },
    cardHeader('Recent activity', 'Latest records permitted for your current identity.'),
    activities.length
      ? node(
          'ul',
          { class: 'list-reset activity-list' },
          activities.map((a) =>
            node(
              'li',
              {},
              node('strong', {}, a.title || titleCase(a.action) || 'Activity'),
              a.detail ? node('p', {}, asText(a.detail)) : null,
              a.date ? node('time', { datetime: String(a.date) }, prettyDate(a.date)) : null,
            ),
          ),
        )
      : node('p', { class: 'empty' }, 'No recent activity is available.'),
  );
  mainInner.append(node('div', { class: 'workspace-grid' }, available, recent));
}

function primaryKey(row) {
  const keys = Object.keys(row);
  return (
    [
      'title',
      'name',
      'label',
      'display_name',
      'full_name',
      'resource_name',
      'professional_name',
      'project_name',
      'organisation_name',
      'office_name',
      'reference',
      'reference_code',
      'required_expertise',
      'professional',
      'specialist',
      'contributor',
      'resource',
      'reviewer',
      'signer_name',
      'metric_name',
      'heading',
      'project',
      'decision_type',
      'edition',
      'revision',
      'receipt_ref',
      'findings',
      'description',
      'username',
      'edition_number',
      'revision_number',
      'id',
    ].find((key) => keys.includes(key) && row[key] !== null && row[key] !== '') || keys[0]
  );
}
function isProtectedKey(key) {
  return /password|token|secret|credential/i.test(key);
}
function metaText(value) {
  if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) {
    const d = new Date(value);
    if (!Number.isNaN(d.getTime()))
      return (
        new Intl.DateTimeFormat('en-GB', {
          day: 'numeric',
          month: 'short',
          year: 'numeric',
          hour: '2-digit',
          minute: '2-digit',
          timeZone: 'UTC',
        }).format(d) + ' UTC'
      );
  }
  return asText(value);
}
function recordMeta(row, keys) {
  return node(
    'dl',
    { class: 'record-meta' },
    keys.map((k) =>
      node('div', {}, node('dt', {}, titleCase(k)), node('dd', {}, metaText(row[k]))),
    ),
  );
}
function recordCard(value, sectionKey = '') {
  const row = value && typeof value === 'object' && !Array.isArray(value) ? value : { value };
  const main = primaryKey(row);
  let heading = asText(row[main]);
  if (sectionKey === 'editions')
    heading = 'Edition ' + asText(row.edition) + ' · Resource ' + asText(row.resource_id);
  else if (sectionKey === 'revisions')
    heading = 'Revision ' + asText(row.revision) + ' · Record ' + asText(row.record_id);
  else if (sectionKey === 'submissions') heading = 'Receipt ' + asText(row.receipt_ref);
  else if (sectionKey === 'snapshots') heading = titleCase(row.metric_name);
  else if (main === 'id') heading = 'Record ' + heading;
  const statusKey = [
    'status',
    'state',
    'decision',
    'disclosure_status',
    'classification',
    'role',
    'visibility',
    'review_status',
    'assignment_status',
    'lifecycle_status',
    'ownership_status',
  ].find((k) => row[k] !== undefined && k !== main);
  const keys = Object.keys(row).filter((k) => k !== main && k !== statusKey && !isProtectedKey(k));
  const front = keys
    .filter(
      (k) =>
        !/(hash|fingerprint|payload|json|_at$|signature|notes|description|details|content|digest|findings)/i.test(
          k,
        ),
    )
    .slice(0, 4);
  const rest = keys.filter((k) => !front.includes(k));
  return node(
    'article',
    { class: 'record-card' },
    node(
      'div',
      { class: 'record-primary' },
      node('h3', {}, heading),
      statusKey ? badge(asText(row[statusKey])) : null,
    ),
    front.length ? recordMeta(row, front) : null,
    rest.length
      ? node(
          'details',
          { class: 'record-detail' },
          node('summary', {}, 'More details'),
          recordMeta(row, rest),
        )
      : null,
  );
}
function sectionView(section, filter = '') {
  const all = Array.isArray(section.rows) ? section.rows : [];
  const rows = filter
    ? all.filter((row) =>
        Object.entries(row).some(
          ([k, value]) => !isProtectedKey(k) && asText(value).toLowerCase().includes(filter),
        ),
      )
    : all;
  const count = node(
    'span',
    { class: 'counter' },
    rows.length + ' ' + (rows.length === 1 ? 'record' : 'records'),
  );
  const label = section.title || titleCase(section.key) || 'Records';
  return node(
    'section',
    {
      class: 'card record-section',
      id: idFor('section', section.key || section.title),
      tabindex: '-1',
    },
    cardHeader(label, section.description, count),
    rows.length
      ? node(
          'div',
          { class: 'record-grid' },
          rows.map((row) => recordCard(row, section.key)),
        )
      : node(
          'p',
          { class: 'empty' },
          filter
            ? 'No records match this filter.'
            : 'No records available for your current access.',
        ),
  );
}
function fillRecords() {
  rowContainer.replaceChildren();
  const sections = state.page?.sections || [];
  if (!sections.length)
    rowContainer.append(node('section', { class: 'card empty' }, 'No records are available.'));
  else
    sections.forEach((section) =>
      rowContainer.append(sectionView(section, state.filter.toLowerCase().trim())),
    );
}
function renderDomain(data) {
  state.actions = Array.isArray(data.actions) ? data.actions : [];
  state.page = data;
  rowContainer = node('div', { class: 'records-column' });
  const filter = node('input', {
    type: 'search',
    class: 'search-input',
    placeholder: 'Filter visible records…',
    'aria-label': 'Filter visible records',
    value: state.filter,
    on: {
      input: (e) => {
        state.filter = e.target.value;
        fillRecords();
      },
    },
  });
  const toolbar = node('div', { class: 'domain-toolbar' }, filter);
  if ((data.sections || []).length > 1) {
    const jump = node(
      'select',
      { class: 'search-input section-jump', 'aria-label': 'Jump to record section' },
      node('option', { value: '' }, 'Jump to record section'),
    );
    data.sections.forEach((section) =>
      jump.append(
        node(
          'option',
          { value: idFor('section', section.key || section.title) },
          section.title || titleCase(section.key),
        ),
      ),
    );
    jump.addEventListener('change', () => {
      const target = document.getElementById(jump.value);
      if (target) {
        target.scrollIntoView({ block: 'start' });
        target.focus({ preventScroll: true });
      }
    });
    toolbar.append(jump);
  }
  mainInner.append(toolbar);
  const workflowColumn = node('div', { class: 'workflow-column' }, workflowView());
  if (state.route === 'inspections') {
    queuePanel = queueView();
    workflowColumn.append(queuePanel);
  }
  mainInner.append(node('div', { class: 'domain-shell' }, workflowColumn, rowContainer));
  fillRecords();
}
function workflowView() {
  const heading = cardHeader(
    'Workflows',
    state.actions.length
      ? 'Choose an available action. Rules are checked by the server.'
      : 'You have read-only access in this area.',
  );
  const card = node('section', { class: 'card workflow-card' }, heading);
  if (!state.actions.length) {
    card.append(node('p', { class: 'empty' }, 'No actions are available for your current role.'));
    return card;
  }
  const selector = node('select', { id: 'workflow-select' });
  state.actions.forEach((a) =>
    selector.append(node('option', { value: a.key }, a.label || titleCase(a.key))),
  );
  state.action = state.actions.some((a) => a.key === state.action)
    ? state.action
    : state.actions[0].key;
  selector.value = state.action;
  const details = node('div', { class: 'action-details' });
  function choose() {
    state.action = selector.value;
    const action = state.actions.find((a) => a.key === state.action);
    details.replaceChildren();
    if (action.description) details.append(node('p', {}, action.description));
    details.append(buildActionForm(action));
  }
  selector.addEventListener('change', choose);
  card.append(
    node(
      'div',
      { class: 'card-pad action-picker' },
      labelField('workflow-select', 'Select workflow', selector),
      details,
    ),
  );
  choose();
  return card;
}
function randomId() {
  return (
    globalThis.crypto?.randomUUID?.() ||
    'nexus-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)
  );
}
function makeControl(field, formKey) {
  const id = idFor(formKey, field.name);
  let type = field.type || 'text';
  const attrs = {
    id,
    name: field.name,
    required: field.required || false,
    placeholder: field.placeholder,
    min: field.min,
    max: field.max,
    step: field.step,
    autocomplete: 'off',
  };
  let control,
    value = field.value ?? field.default ?? field.defaultValue ?? '';
  if (field.name === 'request_id' && !value) value = randomId();
  if (field.name === 'captured_at' && !value) {
    const stamp = new Date(Date.now() - 60000);
    value = new Date(stamp.getTime() - stamp.getTimezoneOffset() * 60000)
      .toISOString()
      .slice(0, 16);
  }
  if (type === 'hidden') return node('input', { ...attrs, type: 'hidden', value });
  if (type === 'select' || Array.isArray(field.options)) {
    control = node('select', { ...attrs, multiple: field.multiple || false });
    if (!field.multiple)
      control.append(
        node(
          'option',
          { value: '' },
          field.required
            ? (field.options || []).length
              ? 'Choose one…'
              : 'No eligible records'
            : 'None / not specified',
        ),
      );
    for (const option of field.options || []) {
      const o = typeof option === 'object' ? option : { value: option, label: asText(option) };
      control.append(node('option', { value: String(o.value) }, o.label ?? asText(o.value)));
    }
    if (field.multiple && Array.isArray(value)) {
      Array.from(control.options).forEach(
        (o) => (o.selected = value.map(String).includes(o.value)),
      );
    } else control.value = String(value);
  } else if (type === 'textarea' || type === 'json') {
    control = node(
      'textarea',
      { ...attrs, rows: 4 },
      typeof value === 'object' ? JSON.stringify(value, null, 2) : value,
    );
  } else if (type === 'checkbox' || type === 'boolean') {
    control = node('input', { ...attrs, type: 'checkbox', checked: Boolean(value) });
    const box = node('div', { class: 'field' });
    const line = node(
      'div',
      { class: 'checkbox-line' },
      control,
      node('label', { for: id }, field.label || titleCase(field.name)),
    );
    box.append(line);
    if (field.hint || field.description) {
      const help = id + '-help';
      control.setAttribute('aria-describedby', help);
      box.append(node('small', { class: 'help', id: help }, field.hint || field.description));
    }
    return box;
  } else {
    if (
      ![
        'text',
        'number',
        'date',
        'datetime-local',
        'email',
        'tel',
        'url',
        'time',
        'password',
        'search',
      ].includes(type)
    )
      type = 'text';
    control = node('input', { ...attrs, type, value });
  }
  return labelField(
    id,
    field.label || titleCase(field.name),
    control,
    field.hint || field.description,
    field.required,
  );
}
function gatherForm(form, action) {
  const body = {};
  for (const field of action.fields || []) {
    const c = form.elements.namedItem(field.name);
    if (!c) continue;
    if (c.type === 'checkbox') {
      body[field.name] = c.checked;
      continue;
    }
    if (c.multiple) {
      body[field.name] = Array.from(c.selectedOptions).map((o) => {
        const matching = (field.options || []).find(
          (x) => String(typeof x === 'object' ? x.value : x) === o.value,
        );
        return matching && typeof matching === 'object' ? matching.value : o.value;
      });
      continue;
    }
    const value = c.value;
    if (value === '' && !field.required) {
      continue;
    }
    if (c.type === 'number') {
      body[field.name] = Number(value);
      continue;
    }
    if (c.type === 'datetime-local') {
      body[field.name] = new Date(value).toISOString();
      continue;
    }
    if (field.type === 'json') {
      try {
        body[field.name] = JSON.parse(value);
      } catch {
        throw new Error((field.label || field.name) + ' must contain valid JSON.');
      }
      continue;
    }
    if (c.tagName === 'SELECT') {
      const matching = (field.options || []).find(
        (x) => String(typeof x === 'object' ? x.value : x) === value,
      );
      body[field.name] = matching && typeof matching === 'object' ? matching.value : value;
      continue;
    }
    body[field.name] = value;
  }
  if (state.route === 'inspections' && action.key === 'sync' && !body.request_id)
    body.request_id = randomId();
  return body;
}
function evidenceView(data) {
  const items = Object.entries(data).filter(([k]) => !isProtectedKey(k));
  return node(
    'div',
    { class: 'evidence-rows' },
    items.map(([key, value]) =>
      node(
        'div',
        { class: 'evidence-item' },
        node('h3', {}, titleCase(key)),
        value && typeof value === 'object' && !Array.isArray(value)
          ? recordMeta(
              value,
              Object.keys(value).filter((k) => !isProtectedKey(k)),
            )
          : Array.isArray(value)
            ? value.length
              ? node(
                  'ul',
                  { class: 'list-reset evidence-list' },
                  value.map((item) =>
                    node(
                      'li',
                      {},
                      typeof item === 'object'
                        ? recordMeta(
                            item,
                            Object.keys(item).filter((k) => !isProtectedKey(k)),
                          )
                        : asText(item),
                    ),
                  ),
                )
              : node('p', {}, 'None')
            : node('p', {}, asText(value)),
      ),
    ),
  );
}
function buildActionForm(action) {
  const result = node('div', { class: 'result-box', 'aria-live': 'polite' });
  const form = node('form', { class: 'action-form' });
  for (const field of action.fields || []) form.append(makeControl(field, 'action-' + action.key));
  const unavailable = (action.fields || []).some(
    (f) => f.required && Array.isArray(f.options) && !f.options.length,
  );
  const submit = node(
    'button',
    { type: 'submit', class: 'btn btn-primary btn-full', disabled: unavailable },
    action.label || 'Submit',
  );
  if (unavailable)
    form.append(
      messageBox(
        'This workflow has no eligible records for one or more required selections. Complete prerequisite actions or switch to an authorised role.',
        'warning',
      ),
    );
  form.append(submit);
  const offline = state.route === 'inspections' && action.key === 'sync';
  if (offline) {
    const save = button('Save as offline draft', 'secondary', () => {
      if (!form.reportValidity()) return;
      try {
        const body = gatherForm(form, action);
        saveDraft(body);
        if (form.elements.namedItem('request_id'))
          form.elements.namedItem('request_id').value = randomId();
        result.replaceChildren(
          messageBox(
            'Inspection saved on this device. Open the offline queue to synchronise when connected.',
          ),
        );
        refreshQueue();
      } catch (e) {
        result.replaceChildren(messageBox(errorText(e), 'error'));
      }
    });
    save.classList.add('btn-full');
    save.disabled = unavailable;
    form.append(
      save,
      node(
        'p',
        { class: 'muted' },
        'Use synthetic assessment data only. Offline drafts remain on this device until synchronised or removed.',
      ),
    );
  }
  form.append(result);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const route = state.route;
    if (state.pending) return;
    let payload;
    try {
      payload = gatherForm(form, action);
    } catch (e) {
      result.replaceChildren(messageBox(errorText(e), 'error'));
      return;
    }
    state.pending = true;
    submit.disabled = true;
    const old = submit.textContent;
    submit.textContent = 'Submitting…';
    result.replaceChildren();
    try {
      const answer = await request('/api/' + route + '/' + encodeURIComponent(action.key), {
        method: 'POST',
        body: payload,
      });
      if (offline) {
        try {
          removeDraft(payload.request_id);
        } catch {
          /* server result remains authoritative */
        }
      }
      if (state.route === route && state.user) {
        await navigate(route, { keepAction: true });
        showNotice(answer.message || 'Action completed successfully.', workflowResultKind(answer));
        if (answer.data && typeof answer.data === 'object')
          noticeArea.append(
            node(
              'details',
              { class: 'card card-pad record-detail' },
              node('summary', {}, 'View returned evidence'),
              evidenceView(answer.data),
            ),
          );
      }
    } catch (e) {
      if (offline && !e.status) {
        try {
          saveDraft(payload);
          if (form.elements.namedItem('request_id'))
            form.elements.namedItem('request_id').value = randomId();
          refreshQueue();
          result.replaceChildren(
            messageBox(
              'Connection unavailable. Your inspection is saved as an offline draft. Retry from the queue.',
              'warning',
            ),
          );
        } catch (storageError) {
          result.replaceChildren(messageBox(errorText(storageError), 'error'));
        }
      } else
        result.replaceChildren(
          messageBox(errorText(e) + (e.details ? ' — ' + asText(e.details) : ''), 'error'),
        );
    } finally {
      state.pending = false;
      submit.disabled = false;
      submit.textContent = old;
    }
  });
  return form;
}

// Offline submission queue. Only the signed-in identity's locally entered draft
// is read; no server records, passwords or access tokens are persisted with it.
function queueKey() {
  return 'nexus.inspection.queue.' + String(state.user?.id ?? state.user?.username ?? 'none');
}
function getDrafts() {
  try {
    const items = JSON.parse(localStorage.getItem(queueKey()) || '[]');
    return Array.isArray(items) ? items : [];
  } catch {
    return [];
  }
}
function writeDrafts(drafts) {
  try {
    localStorage.setItem(queueKey(), JSON.stringify(drafts));
  } catch {
    throw new Error(
      'This browser could not store the inspection draft. Keep the form open and reconnect.',
    );
  }
}
function saveDraft(body) {
  if (!body.request_id) body.request_id = randomId();
  const drafts = getDrafts().filter((d) => d.request_id !== body.request_id);
  drafts.push({ request_id: body.request_id, body, saved: new Date().toISOString() });
  writeDrafts(drafts);
}
function removeDraft(id) {
  if (id) writeDrafts(getDrafts().filter((d) => d.request_id !== id));
}
function queueContents(container) {
  const drafts = getDrafts();
  container.replaceChildren();
  if (!drafts.length) {
    container.append(node('p', { class: 'muted' }, 'No pending offline submissions.'));
    return;
  }
  const listing = node('ul', { class: 'list-reset queue-list' });
  for (const draft of drafts) {
    const status = node('div', { 'aria-live': 'polite' });
    const sync = button('Synchronise', 'primary', async () => {
      sync.disabled = true;
      status.replaceChildren();
      try {
        const answer = await request('/api/inspections/sync', { method: 'POST', body: draft.body });
        removeDraft(draft.request_id);
        await navigate('inspections', { keepAction: true });
        showNotice(
          answer.message || 'Offline submission synchronised.',
          workflowResultKind(answer),
        );
      } catch (e) {
        status.append(messageBox(errorText(e), 'error'));
        sync.disabled = false;
      }
    });
    const del = button('Remove', 'danger', () => {
      try {
        removeDraft(draft.request_id);
        queueContents(container);
      } catch (e) {
        status.replaceChildren(messageBox(errorText(e), 'error'));
      }
    });
    const detail = String(
      draft.body.findings || draft.body.notes || draft.body.title || draft.request_id,
    );
    listing.append(
      node(
        'li',
        { class: 'queue-item' },
        node('strong', {}, detail.length > 120 ? detail.slice(0, 117) + '…' : detail),
        node('small', {}, 'Saved ' + prettyDate(draft.saved)),
        node('small', {}, 'Request: ' + draft.request_id),
        node('div', { class: 'actions-row' }, sync, del),
        status,
      ),
    );
  }
  container.append(listing);
}
function queueView() {
  const contents = node('div', { class: 'card-pad', id: 'offline-queue-content' });
  queueContents(contents);
  return node(
    'section',
    { class: 'card' },
    cardHeader(
      'Offline inspection queue',
      'Local drafts await a successful server synchronisation.',
    ),
    contents,
  );
}
function refreshQueue() {
  const c = document.getElementById('offline-queue-content');
  if (c) queueContents(c);
}

function renderSearch() {
  const results = node('div', { class: 'search-results', 'aria-live': 'polite' });
  const input = node('input', {
    id: 'resource-query',
    type: 'search',
    class: 'search-input',
    placeholder: 'Search terms, skills, or procedure names…',
    required: true,
  });
  const find = node('button', { class: 'btn btn-primary', type: 'submit' }, 'Search');
  const form = node(
    'form',
    {
      class: 'search-panel',
      on: {
        submit: async (event) => {
          event.preventDefault();
          find.disabled = true;
          results.replaceChildren(
            node('p', { class: 'card empty', role: 'status' }, 'Searching permitted resources…'),
          );
          try {
            const data = await request('/api/search?q=' + encodeURIComponent(input.value.trim()));
            results.replaceChildren(
              sectionView({ title: 'Knowledge resources', rows: data.resources || [] }),
              sectionView({ title: 'Specialists', rows: data.experts || [] }),
            );
          } catch (e) {
            results.replaceChildren(messageBox(errorText(e), 'error'));
          } finally {
            find.disabled = false;
          }
        },
      },
    },
    labelField('resource-query', 'Search engineering knowledge and people', input),
    find,
  );
  mainInner.append(node('section', { class: 'card card-pad' }, form), results);
}
async function initialise() {
  if (!state.token) {
    renderLogin();
    return;
  }
  try {
    const user = await request('/api/me');
    state.user = user.user || user;
    if (!state.user?.id && !state.user?.username) throw new Error('Invalid session identity.');
    renderShell();
    await navigate(readRoute());
  } catch (e) {
    const known = e.status === 0 ? recall('nexus.user') : null;
    if (known) {
      // No connection: reopen the inspection form for the identity already signed in.
      state.user = known;
      location.hash = '#/inspections';
      renderShell();
      await navigate('inspections');
      setConnection(false);
      return;
    }
    clearSession();
    renderLogin(errorText(e));
  }
}
if ('serviceWorker' in navigator)
  navigator.serviceWorker.register('/sw.js').catch(() => {
    /* the app also works without it */
  });
initialise();
