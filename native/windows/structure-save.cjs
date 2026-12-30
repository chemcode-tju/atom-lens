'use strict';

const fs = require('node:fs');
const path = require('node:path');
const {randomUUID} = require('node:crypto');

const structures = /^(?:POSCAR|CONTCAR|XDATCAR|CHG|CHGCAR|CHGDIFF|AECCAR[012]|PARCHG|LOCPOT|ELFCAR|dump|data)(?:[_ -][A-Za-z0-9_+-]+)*$|\.(?:(?:ext)?xyz|dump|lammpstrj)(?:\.gz)?$|\.(?:vasp|traj|gro|data|lmp|lammps|trr|xtc|pdb|cif|mmcif|chg|chgcar|chgdiff|parchg|locpot|elfcar|txt|lens\.json)$/i;
const invalid = 'Invalid export chunk.';

function validName(name, size) {
  return Number.isSafeInteger(size) && size > 0 && typeof name === 'string' && name.length <= 255 &&
    !/[\x00-\x1f\x7f<>:"/\\|?*]|^[. ]|[. ]$|^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(name) &&
    structures.test(name);
}

class StructureSaves {
  constructor() { this.files = new Map(); }

  // Only main.cjs obtains a target from the user's native save dialog.
  begin(target, {name, size}) {
    if (!validName(name, size) || !path.isAbsolute(target) || !validName(path.basename(target), size) ||
        path.extname(target).toLowerCase() !== path.extname(name).toLowerCase())
      throw Error('Keep the suggested filename extension.');
    if (fs.existsSync(target)) throw Error('This file already exists. Choose a new name.');
    const temporary = path.join(path.dirname(target), '.atom-lens-' + randomUUID() + '.partial');
    const handle = randomUUID();
    const fd = fs.openSync(temporary, 'wx', 0o600);
    this.files.set(handle, {target, temporary, fd, size, offset: 0});
    return {handle};
  }

  process(action, {handle, data, offset}) {
    if (action === 'structureCancel') {
      this.cancel(handle);
      return {cancelled: true};
    }
    const file = this.files.get(handle);
    if (!file) throw Error(invalid);
    if (action === 'structureAppend') {
      if (offset !== file.offset || typeof data !== 'string' || !data.length || data.length > 1048576 ||
          data.length % 4 !== 0 || !/^[A-Za-z0-9+/]+={0,2}$/.test(data)) throw Error(invalid);
      const bytes = Buffer.from(data, 'base64');
      if (!bytes.length || bytes.length > file.size - file.offset) throw Error(invalid);
      try {
        for (let written = 0; written < bytes.length;) {
          const count = fs.writeSync(file.fd, bytes, written, bytes.length - written);
          if (!count) throw Error('Cannot write the whole file.');
          written += count;
        }
        file.offset += bytes.length;
        return {next: file.offset};
      } catch (error) {
        this.cancel(handle);
        throw error;
      }
    }
    if (action !== 'structureFinish' || file.offset !== file.size) throw Error(invalid);
    try {
      fs.closeSync(file.fd);
      file.fd = null;
      // Unlike rename(), neither path can replace a concurrently created file.
      try { fs.linkSync(file.temporary, file.target); }
      catch (error) {
        if (!['EINVAL', 'EPERM', 'EOPNOTSUPP', 'ENOSYS', 'ENOTSUP'].includes(error.code)) throw error;
        fs.copyFileSync(file.temporary, file.target, fs.constants.COPYFILE_EXCL);
      }
      return {path: file.target};
    } finally {
      this.cancel(handle);
    }
  }

  cancel(handle) {
    const file = this.files.get(handle);
    if (!file) return;
    this.files.delete(handle);
    try { if (file.fd !== null) fs.closeSync(file.fd); }
    finally { fs.rmSync(file.temporary, {force: true}); }
  }

  close() {
    for (const handle of this.files.keys()) {
      try { this.cancel(handle); }
      catch (error) { console.warn('Cannot remove interrupted Atom Lens transfer.', error.code); }
    }
  }
}
module.exports = {StructureSaves, validName};
