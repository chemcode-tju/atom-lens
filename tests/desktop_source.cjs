// Raw DOM/VM fixtures use the same shell modules that DesktopHost inlines.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, '../native', name), 'utf8');
module.exports = read('desktop.html')
  .replace('/*desktop-locations*/', () => read('locations.js'))
  .replace('/*desktop-tabs*/', () => read('tabs.js'))
  .replace('/*desktop-tour*/', () => read('tour.js'))
  .replace('/*desktop-tab-styles*/', () => read('tabs.css'))
  .replace('/*desktop-recents*/', () => read('recents.js'));
