'use strict';
// Babylon's own icons: lines on a grid of 24, in the colour of the text around them. Loaded first, because every button asks here for its icon.
const ICONS = {
  dashboard: 'M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z', library: 'M4 5h16v14H4zM8 5v14M16 5v14M4 9.500h4M4 14.500h4M16 9.500h4M16 14.500h4',
  channels: 'M3 8h18v12H3zM8 3l4 5 4-5', attention: 'M12 4L2.500 20h19zM12 10v4.500M12 17.200v.1', indexers: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18',
  logs: 'M3 5h18v14H3zM7 9.500l3 2.500-3 2.500M12.500 15H17', tasks: 'M4 6.500l1.500 1.500L8 5M4 16.500l1.500 1.500L8 15M12 7h8M12 17h8', automation: 'M13 3L5 13.500h6L10 21l9-11h-6.500z',
  setup: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4', first: 'M5 21V4M5 4h13l-3 4.500 3 4.500H5',
  edit: 'M4 20l1-4.500L16 4.500 19.500 8 8.500 19zM13.500 7l3.500 3.500', eye: 'M2.500 12c5-8 14-8 19 0-5 8-14 8-19 0zM12 9.200a2.800 2.800 0 1 0 0 5.600 2.800 2.800 0 0 0 0-5.600z', eyeoff: 'M4 4l16 16M9.500 6.300C14 5 18.500 7.200 21.500 12c-.8 1.300-1.800 2.400-2.800 3.300M6 7.800C4.700 8.900 3.500 10.300 2.500 12c3.400 5.400 8.500 7.200 13 5.400',
  play: 'M7 4.500v15l12-7.500z', stop: 'M6 6h12v12H6z', pause: 'M8 5v14M16 5v14', restart: 'M19.500 12a7.500 7.500 0 1 1-2.300-5.400M17.500 3v4h-4', trash: 'M4 7h16M9 7V4h6v3M6.500 7l1 13h9l1-13M10 11v5.500M14 11v5.500',
  plus: 'M12 5v14M5 12h14', search: 'M10.500 4a6.500 6.500 0 1 0 0 13 6.500 6.500 0 0 0 0-13zM15.200 15.200L20.500 20.500', copy: 'M8 8h12v12H8zM16 8V4H4v12h4', calendar: 'M4 6h16v14H4zM4 10.500h16M8.500 3.500V8M15.500 3.500V8',
  image: 'M4 5h16v14H4zM4 16l4.500-4.500 4 4 2.500-2.500 5 5M15.500 8.500v.1', build: 'M4 20h16M7 20v-6h10v6M9.500 14V8.500h5V14M12 8.500V4', look: 'M12 3.500a8.500 8.500 0 1 0 0 17zM12 3.500a8.500 8.500 0 0 1 0 17', film: 'M4 9h16v11H4zM4 9l1-4 15-1.500V9M9 8.500l2-4M14 8.500l2-4.500',
  undo: 'M8 5L4 9l4 4M4 9h10a5.500 5.500 0 0 1 0 11H9', power: 'M12 3v8.500M7 6.500a7.500 7.500 0 1 0 10 0', more: 'M5.500 12v.1M12 12v.1M18.500 12v.1', external: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
  cpu: 'M6 6h12v12H6zM10 10h4v4h-4zM9 2.500V6M15 2.500V6M9 18v3.500M15 18v3.500M2.500 9H6M2.500 15H6M18 9h3.500M18 15h3.500', memory: 'M3 7h18v9H3zM7 10v3M12 10v3M17 10v3M6 16v3M10 16v3M14 16v3M18 16v3', disk: 'M4 14l2.500-9h11l2.500 9M4 14h16v6H4zM16.500 17v.1',
  people: 'M9 5a3.200 3.200 0 1 0 0 6.400A3.200 3.200 0 0 0 9 5zM3 20c0-7 12-7 12 0M16 5.300a3.200 3.200 0 0 1 0 5.900M17.500 14.300c2.300.8 3.500 2.700 3.500 5.700', card: 'M3 6h18v10H3zM9 8.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5zM15 9v4M18 9v4M6 16v3.500', battery: 'M3 8h15v8H3zM21 11v2M6 11v2M9 11v2',
  left: 'M14.500 5l-7 7 7 7', right: 'M9.500 5l7 7-7 7', up: 'M5 14.500l7-7 7 7', down: 'M5 9.500l7 7 7-7', check: 'M4.500 12.500l5 5 10-11', link: 'M10 14a4 4 0 0 0 5.700 0l3.300-3.300a4 4 0 0 0-5.700-5.700L12 6.300M14 10a4 4 0 0 0-5.700 0L5 13.300A4 4 0 0 0 10.700 19l1.300-1.300',
  key: 'M8 11a4.500 4.500 0 1 0 0 9 4.500 4.500 0 0 0 0-9zM11.200 12.300L20 3.500M16 7.500l3 3', close: 'M6 6l12 12M18 6L6 18', download: 'M12 4v11M7 10.500l5 5 5-5M4 20h16', sliders: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4',
};
// What a button says decides its icon. Buttons without an entry stay plain, so not everything has a picture.
const BUTTON_ICONS = { Edit: 'edit', 'Edit in Babylon': 'edit', Preview: 'eye', 'Draw cards': 'image', Build: 'build', Rebuild: 'build', 'Plan ahead': 'calendar', 'Apply look': 'look', 'New clips': 'film', 'Put back': 'undo', 'Take off air': 'power',
  Watch: 'play', 'Watch channel': 'play', Start: 'play', Run: 'play', 'Run now': 'play', Stop: 'stop', Restart: 'restart', Logs: 'logs', Remove: 'trash', Delete: 'trash', 'Remove it': 'trash', 'Remove rule': 'trash', 'Remove group': 'trash', 'Remove step': 'trash', Hide: 'eyeoff',
  Add: 'plus', 'Add rule': 'plus', 'Add group': 'plus', 'Add to the programme': 'plus', 'Add a step': 'plus', 'Add step': 'plus', 'New automation': 'plus', Create: 'plus', Request: 'plus', Search: 'search', 'Search again': 'search', 'Try another': 'restart', 'Look for another': 'restart', 'Find a 1080p file': 'search', 'Find another file': 'search',
  'Check again': 'restart', 'Test all': 'check', Test: 'check', Copy: 'copy', Clear: 'close', Pause: 'pause', Continue: 'play', Earlier: 'left', Later: 'right', 'Move up': 'up', 'Move down': 'down', 'Turn on': 'power', 'Turn off': 'power', Follow: 'eye', More: 'more',
  Connect: 'link', Disconnect: 'power', 'Change key': 'key', 'Set up': 'sliders', Change: 'edit', 'Open Channels': 'channels', 'Show more': 'down', 'Show passwords': 'eye', 'Hide passwords': 'eyeoff', 'Set up the card': 'sliders', Install: 'download', Prepare: 'check' };
const TILE_ICONS = { 'Watching now': 'people', Processor: 'cpu', Memory: 'memory', 'NVIDIA card': 'card', 'Free disk space': 'disk', Battery: 'battery' };

function icon(name) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), path = document.createElementNS(NS, 'path');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('class', 'icon'); svg.setAttribute('aria-hidden', 'true'); path.setAttribute('d', ICONS[name]); svg.append(path); return svg;
}
function buttonIcon(text) {
  const name = Object.hasOwn(BUTTON_ICONS, text) ? BUTTON_ICONS[text] : /^Find it in /.test(text) ? 'search' : null;
  return name ? [icon(name)] : [];
}
// Give a button another text, with the icon that belongs to it
function relabel(button, text) { button.textContent = text; button.prepend(...buttonIcon(text)); }
for (const b of document.querySelectorAll('nav [data-view]')) b.prepend(icon(b.dataset.view === 'media' ? 'library' : b.dataset.view));
for (const b of document.querySelectorAll('main button, dialog button')) b.prepend(...buttonIcon(b.textContent.trim()));
