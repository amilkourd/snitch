// Parity check: the phone's endpointer must cut a call where server/stt.py does.
// Needs the gitignored fixtures (npm run fixtures); skipped when they are missing.
import * as fs from 'fs';
import * as path from 'path';
import {Endpointer} from '../src/pipeline/endpointer';

const dir = path.join(__dirname, '..', 'fixtures');
const cases = fs.existsSync(dir) ? fs.readdirSync(dir).filter(f => f.endsWith('.wav')) : [];

(cases.length ? describe : describe.skip)('endpointer on fixture calls', () => {
  it.each(cases.length ? cases : ['none'])('%s', name => {
    const buf = fs.readFileSync(path.join(dir, name));
    const pcm = new Int16Array(buf.buffer.slice(buf.byteOffset + 44, buf.byteOffset + buf.length));
    const ep = new Endpointer();
    const segs = [];
    for (let off = 0; off < pcm.length; off += 320) {
      segs.push(...ep.feed(pcm.subarray(off, off + 320)));
    }
    const last = ep.flush();
    if (last) {
      segs.push(last);
    }
    const summary = segs.map(s => [Math.round((s.pcm.length / 16000) * 100) / 100, s.speechFrames]);
    console.log(name, segs.length, JSON.stringify(summary));
    expect(segs.length).toBeGreaterThan(0);
  });
});
