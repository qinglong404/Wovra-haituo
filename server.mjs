import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { Readable } from 'node:stream';
import { handleApi } from './src/gateway.mjs';
const port = Number(process.env.PORT || 8787);
const page = await readFile(new URL('./public/index.html', import.meta.url));
createServer(async (incoming, outgoing) => {
  const protocol = incoming.headers['x-forwarded-proto'] === 'https' ? 'https' : 'http';
  const host = incoming.headers.host || 'localhost';
  try {
    const url = new URL(incoming.url, protocol + '://' + host);
    if (url.pathname.startsWith('/api/')) {
      const options = {method:incoming.method, headers:incoming.headers};
      if (!['GET','HEAD'].includes(incoming.method)) {
        options.body = Readable.toWeb(incoming);
        options.duplex = 'half';
      }
      const response = await handleApi(new Request(url, options), process.env);
      outgoing.writeHead(response.status, Object.fromEntries(response.headers));
      outgoing.end(Buffer.from(await response.arrayBuffer()));
      return;
    }
    if (['/','/index.html'].includes(url.pathname) && ['GET','HEAD'].includes(incoming.method)) {
      outgoing.writeHead(200, {'Content-Type':'text/html; charset=utf-8','X-Content-Type-Options':'nosniff'});
      outgoing.end(incoming.method === 'HEAD' ? undefined : page);
      return;
    }
    outgoing.writeHead(404).end('Not found');
  } catch { outgoing.writeHead(400).end('Bad request'); }
}).listen(port, '127.0.0.1', () => console.log('海拓工作台 http://127.0.0.1:' + port));
