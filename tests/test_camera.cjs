// Run with: node --test tests/test_camera.cjs
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {execFileSync} = require('node:child_process');
const root = path.resolve(__dirname,'..');
const source = fs.readFileSync(path.join(root,'static/camera.js'),'utf8');

function setup(overrides={}) {
  const streams=[], readers=[], errors=[], scans=[], statuses=[], constraints=[];
  function makeStream(){
    const track={stopped:false, stop(){this.stopped=true;},getSettings(){return {deviceId:'rear'};}};
    const stream={track,getTracks:()=>[track],getVideoTracks:()=>[track]};streams.push(stream);return stream;
  }
  class Reader {
    constructor(){readers.push(this);}
    async decodeFromStream(stream,video,callback){this.callback=callback;this.controls={stopped:false,stop(){this.stopped=true;}};return this.controls;}
    read(text){this.callback({getText:()=>text},null,this.controls);}
  }
  const context={Map,Date,console,setTimeout,clearTimeout,isSecureContext:true,navigator:{mediaDevices:{getUserMedia:async c=>{constraints.push(c);return makeStream();},enumerateDevices:async()=>[]}},ZXingBrowser:{BrowserMultiFormatOneDReader:Reader,BarcodeFormat:{CODE_39:123}},...overrides};
  vm.createContext(context);vm.runInContext(source,context);
  const scanner=new context.KidswayCamera({createVideo:()=>({srcObject:null}),onError:m=>errors.push(m),onStatus:m=>statuses.push(m),onScan:c=>scans.push(c),onDevices:()=>{}});
  return {scanner,streams,readers,errors,scans,statuses,constraints,context,makeStream};
}

test('rear camera, Code 39, two stable frames, single result, camera stops',async()=>{
  const s=setup();await s.scanner.start();
  assert.equal(s.constraints[0].audio,false);
  assert.equal(s.constraints[0].video.facingMode.ideal,'environment');
  assert.equal(s.readers[0].possibleFormats[0],123);
  s.readers[0].read('1234567890');assert.equal(s.scans.length,0);
  s.readers[0].read('1234567890');s.readers[0].read('1234567890');
  assert.deepEqual(s.scans,['1234567890']);
  assert.equal(s.streams[0].track.stopped,true);
  assert.equal(s.readers[0].controls.stopped,true);
});

test('ignore unrelated numbers and inconsistent frames',async()=>{
  const s=setup();await s.scanner.start();
  for(const value of ['ABC','123','123456789012','1234567890','9876543210'])s.readers[0].read(value);
  assert.equal(s.scans.length,0);
  s.readers[0].read('9876543210');assert.deepEqual(s.scans,['9876543210']);
});

test('cancel while permission is pending stops the late stream',async()=>{
  const s=setup();let resolve;
  s.context.navigator.mediaDevices.getUserMedia=()=>new Promise(r=>{resolve=r;});
  const pending=s.scanner.start();await Promise.resolve();s.scanner.stop();const stream=s.makeStream();resolve(stream);await pending;
  assert.equal(stream.track.stopped,true);assert.equal(s.readers.length,0);assert.equal(s.scans.length,0);
});

test('switching cameras releases old stream and ignores old results',async()=>{
  const s=setup();await s.scanner.start();const old=s.readers[0];await s.scanner.start('front');
  assert.equal(s.streams[0].track.stopped,true);
  assert.equal(s.constraints[1].video.deviceId.exact,'front');
  old.read('1234567890');old.read('1234567890');assert.equal(s.scans.length,0);
  assert.equal(s.streams[1].track.stopped,false);
  s.scanner.stop();assert.equal(s.streams[1].track.stopped,true);
});

test('permission denial explains recovery without a leaked stream',async()=>{
  const s=setup();s.context.navigator.mediaDevices.getUserMedia=async()=>{throw Object.assign(new Error(),{name:'NotAllowedError'});};
  await s.scanner.start();assert.match(s.errors[0],/permission/);assert.equal(s.scanner.stream,null);
});

test('HTTP and unsupported browsers have a manual-entry fallback',async()=>{
  const insecure=setup({isSecureContext:false});await insecure.scanner.start();assert.match(insecure.errors[0],/HTTPS/);assert.equal(insecure.streams.length,0);
  const unavailable=setup({navigator:{}});await unavailable.scanner.start();assert.match(unavailable.errors[0],/enter the card number/);
});

test('failed initial decoder download is retried from the local versioned asset',async()=>{
  const s=setup();const decoder=s.context.ZXingBrowser;delete s.context.ZXingBrowser;let request;
  s.context.document={createElement:()=>({setAttribute(){},remove(){}}),head:{appendChild:script=>{request=script;}}};
  const pending=s.scanner.start();assert.match(request.src,/^\/scanner-decoder.js\?v=1.4.0&retry=/);
  s.context.ZXingBrowser=decoder;request.onload();await pending;
  assert.equal(s.readers.length,1);assert.equal(s.errors.length,0);s.scanner.stop();
});

test('decoder download failure shows the friendly error without opening a camera',async()=>{
  const s=setup();delete s.context.ZXingBrowser;let request;
  s.context.document={createElement:()=>({setAttribute(){},remove(){}}),head:{appendChild:script=>{request=script;}}};
  const pending=s.scanner.start();request.onerror();await pending;
  assert.match(s.errors[0],/barcode scanner could not load/);assert.equal(s.streams.length,0);
});

test('closing during decoder recovery never opens the camera afterward',async()=>{
  const s=setup();const decoder=s.context.ZXingBrowser;delete s.context.ZXingBrowser;let request;
  s.context.document={createElement:()=>({setAttribute(){},remove(){}}),head:{appendChild:script=>{request=script;}}};
  const pending=s.scanner.start();s.scanner.stop();s.context.ZXingBrowser=decoder;request.onload();await pending;
  assert.equal(s.streams.length,0);assert.equal(s.scans.length,0);
});

test('real bundled decoder reads the bank-generated barcodes',()=>{
  const ZXing=require(path.join(root,'static/scanner-decoder.js'));
  const codes=['1234567890','9988776655','1000000001'];
  const svgs=JSON.parse(execFileSync(process.env.PYTHON||'python',['-c',`import bank,json; print(json.dumps([bank.barcode(c) for c in ${JSON.stringify(codes)}]))`],{cwd:root,encoding:'utf8',timeout:30000}));
  for(let i=0;i<codes.length;i++)for(const scale of [1,3]){
    const width=Number(svgs[i].match(/viewBox="0 0 (\d+) 50"/)[1])*scale,height=50*scale;
    const rgba=new Uint8ClampedArray(width*height*4).fill(255);
    for(const rect of svgs[i].matchAll(/<rect x="(\d+)" y="0" width="(\d+)" height="50"\/>/g)){
      for(let y=0;y<height;y++)for(let x=Number(rect[1])*scale;x<(Number(rect[1])+Number(rect[2]))*scale;x++){
        const at=(y*width+x)*4;rgba[at]=rgba[at+1]=rgba[at+2]=0;
      }
    }
    const canvas={width,height,getContext:()=>({getImageData:()=>({data:rgba})})};
    const reader=new ZXing.BrowserMultiFormatOneDReader();reader.possibleFormats=[ZXing.BarcodeFormat.CODE_39];
    assert.equal(reader.decodeFromCanvas(canvas).getText(),codes[i]);
  }
});
