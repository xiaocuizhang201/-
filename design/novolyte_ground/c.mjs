import {LibreDwg,Dwg_File_Type} from '@mlightcad/libredwg-web';
import fs from 'fs';
const l=await LibreDwg.create('node_modules/@mlightcad/libredwg-web/wasm');
const b=fs.readFileSync(process.argv[2]);
const m=l.wasmInstance||l; 
try{const FS=l.FS||m.FS; console.log('FS',!!FS, typeof l.dwg_write_dxf, typeof m.dwg_write_dxf);}catch(e){console.log(e)}
const d=l.dwg_read_data(b.buffer.slice(b.byteOffset,b.byteOffset+b.length),Dwg_File_Type.DWG);
const db=l.convert(d);
fs.writeFileSync('db.json',JSON.stringify(db,(k,v)=>typeof v==='bigint'?v.toString():v));
console.log(Object.keys(db),db.entities.length,db.header.INSUNITS,db.header.EXTMIN,db.header.EXTMAX);
