// Runs the Electron e2e suite without showing windows on the developer's desktop.
// On Linux the suite always runs inside Xvfb; Electron is forced to X11 there (see launch() in the spec),
// otherwise a Wayland session would put the windows on the real screen.
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';

const cli = createRequire(import.meta.url).resolve('@playwright/test/cli');
const args = [cli, 'test', ...process.argv.slice(2)];
const env = {...process.env};
delete env.WAYLAND_DISPLAY;
let result;
if (process.platform === 'linux' && !process.env.RIFT_FRAME_TEST_XVFB) {
  if (spawnSync('xvfb-run', ['--help'], {stdio: 'ignore'}).error) {
    console.error('Install xvfb-run (xorg-x11-server-Xvfb) so the desktop tests stay headless.');
    process.exit(2);
  }
  result = spawnSync('xvfb-run', ['-a', '-s', '-screen 0 1600x1000x24', process.execPath, ...args],
    {stdio: 'inherit', env: {...env, RIFT_FRAME_TEST_XVFB: '1'}});
} else {
  result = spawnSync(process.execPath, args, {stdio: 'inherit', env});
}
process.exit(result.status ?? 1);
