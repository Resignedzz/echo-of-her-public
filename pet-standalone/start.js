const { spawn } = require('child_process');
const path = require('path');

const electronPath = require(path.join(__dirname, '..', 'electron-app', 'node_modules', 'electron'));

const args = ['.'];
if (process.env.PET_DEBUG) args.unshift(`--remote-debugging-port=${process.env.PET_DEBUG}`);

const child = spawn(electronPath, args, { cwd: __dirname, stdio: 'inherit' });
child.on('close', (code) => process.exit(code ?? 0));
