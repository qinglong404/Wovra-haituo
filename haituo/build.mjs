// 组装单文件网页：app/shell.html + 与网关共用的 src 模块 + app/v2 脚本与样式 + 内嵌数字字体 → public/index.html
// 用法：node build.mjs [输出路径] [--brand=workdesk|haitop]
//   workdesk（默认）：仓库里的发布名 Wovra Workdesk；haitop：参赛作品名「海拓 AI 2.0」
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const read = p => readFileSync(join(here, p), 'utf8');

// 浏览器端没有模块加载：把 ES 模块的导出收进一个命名空间对象（Wovra / Planner / Flow）
function namespaced(name, file) {
  const code = read(file);
  const names = [...code.matchAll(/^export\s+(?:async\s+)?(?:function|const|let)\s+([A-Za-z_$][\w$]*)/gm)].map(m => m[1]);
  if (/^import\s/m.test(code)) throw new Error(file + ' 不能有 import（浏览器端按命名空间内联）');
  const body = code.replace(/^export\s+/gm, '');
  return `const ${name} = (function () {\n${body}\nreturn { ${names.join(', ')} };\n})();\n`;
}

// Barlow Semi Condensed 的数字与拉丁字符子集（OFL，见 app/fonts/OFL-Barlow.txt），中文用系统字体
const fonts = [400, 500, 600, 700].map(w => {
  const b64 = readFileSync(join(here, 'app/fonts', `num-${w}.woff2`)).toString('base64');
  return `@font-face { font-family: "Haitop Num"; font-style: normal; font-weight: ${w}; font-display: swap; src: url(data:font/woff2;base64,${b64}) format("woff2"); unicode-range: U+0020-007E, U+00A5, U+00B7, U+00D7, U+00B0, U+2013-2014, U+2026, U+2190-2193, U+2212; }`;
}).join('\n');

const modules = [
  '/* 以下三个模块与仓库 haituo/src/*.mjs 同源，构建时按命名空间内联 */',
  namespaced('Wovra', 'src/wovra-task.mjs'),
  namespaced('Planner', 'src/planner.mjs'),
  namespaced('Flow', 'src/workflow.mjs')
].join('\n');

const v2js = ['runtime', 'flows', 'console', 'pages', 'online', 'autoplay', 'stage']
  .map(n => `/* ---- v2/${n}.js ---- */\n` + read(`app/v2/${n}.js`)).join('\n');

let html = read('app/shell.html');
const put = (marker, text) => {
  if (html.split(marker).length !== 2) throw new Error('marker ' + marker);
  html = html.replace(marker, () => text);
};
put('/*@@FONTS@@*/', fonts);
put('/*@@V2CSS@@*/', read('app/v2/app-v2.css'));
put('/*@@MODULES@@*/', modules);
put('/*@@V2JS@@*/', v2js);
html = html.replace('<meta name="format-detection" content="telephone=no">',
  '<meta name="format-detection" content="telephone=no">\n<meta name="description" content="海拓 AI 2.0：替商机拓展人员在 9 个业务系统之间完成从供应商回复到出差落地的协同，关键节点由人拍板。演示版，数据均为虚构。">');

// 品牌：仓库发布用 Wovra Workdesk（与仓库其余部分一致），参赛提交用海拓 AI 2.0。只换名字，不改功能。
const args = process.argv.slice(2);
const brand = (args.find(a => a.startsWith('--brand=')) || '--brand=workdesk').slice('--brand='.length);
if (!['workdesk', 'haitop'].includes(brand)) throw new Error('未知品牌 ' + brand);
if (brand === 'workdesk') {
  const swap = (from, to) => {
    if (!html.includes(from)) throw new Error('找不到要替换的品牌文字：' + from);
    html = html.split(from).join(to);
  };
  swap('<title>海拓 AI 2.0 · 商机推进伙伴</title>', '<title>Wovra Workdesk · 商机推进伙伴</title>');
  swap('<span class="brand-name">海拓</span><span class="brand-sub">AI 2.0</span>', '<span class="brand-name">Wovra</span><span class="brand-sub">WORKDESK</span>');
  swap('<b>海拓 AI 2.0</b><span>商机推进伙伴 · 演示舞台</span>', '<b>Wovra Workdesk</b><span>商机推进伙伴 · 演示舞台</span>');
  swap('海拓 AI 2.0：替商机拓展人员', 'Wovra Workdesk：替商机拓展人员');
  swap('海拓伙伴', 'Wovra 伙伴');
}

const out = args.find(a => !a.startsWith('--')) || join(here, 'public', 'index.html');
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, html);
console.log('built', out, brand, (html.length / 1024).toFixed(0) + ' KB');
