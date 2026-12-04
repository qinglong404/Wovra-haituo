import { mkdir, readFile, writeFile } from 'node:fs/promises';
const here = part => new URL(part, import.meta.url);
const basePath = process.argv[2] || new URL('./reference/海拓.html', import.meta.url);
const read = p => readFile(here(p),'utf8');
const [base, workflow, panel, css, browser] = await Promise.all([
  readFile(basePath,'utf8'), read('./src/workflow.mjs'), read('./src/brief-panel.html'),
  read('./src/brief-panel.css'), read('./src/brief-panel.js')
]);
if (!base.includes('</head>') || !base.includes('</body>')) throw new Error('需要原始海拓单页 HTML');
const script = workflow.replace(/^export /gm, '') + '\n' + browser;
const merged = base.replace('</head>', () => '<meta name="robots" content="noindex,nofollow">\n<style>' + css + '</style>\n</head>')
  .replace('</body>', () => panel + '\n<script>\n{\n' + script + '\n}\n</script>\n</body>')
  .replace('企业智能工作台（单页版）','企业智能工作台（答辩演示）')
  .replaceAll('招商蛇口','南湾城市运营')
  .replaceAll('深圳市地铁集团有限公司','深湾轨道运营有限公司')
  .replaceAll('深圳地铁','深湾轨道');
await mkdir(here('./public/'),{recursive:true});
await writeFile(here('./public/index.html'),merged,'utf8');
