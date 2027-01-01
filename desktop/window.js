// Window rules without Electron: where links may go and where the window may open.
'use strict';

function parse(url) {
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

const sameOrigin = (url, origin) => parse(url)?.origin === origin;
const webLink = (url) => ['http:', 'https:'].includes(parse(url)?.protocol);

/** Saved bounds, unless they are damaged or the title bar would be off every connected screen. */
function restoreBounds(saved, screens) {
  const { x, y, width, height, maximized } = saved || {};
  const valid = [x, y, width, height].every(Number.isInteger) && width >= 480 && height >= 400;
  const visible = valid && screens.some((area) => x + width > area.x + 100 && x < area.x + area.width - 100
    && y >= area.y - 20 && y < area.y + area.height - 50);
  return visible ? { x, y, width, height, maximized: maximized === true } : { width: 1360, height: 900, maximized: false };
}

module.exports = { restoreBounds, sameOrigin, webLink };
