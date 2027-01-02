// Actual Engine Manager component with a hypothetical approved release fixture.
// No publication, external service or real installer mutation occurs.
import assert from "node:assert/strict";
import {createServer} from "vite";
import {fileURLToPath} from "node:url";
const {chromium}=await import(process.env.MAKERVAULT_PLAYWRIGHT_MODULE||"playwright-core");
const root=fileURLToPath(new URL("../../",import.meta.url));
const server=await createServer({root,configFile:false,server:{host:"127.0.0.1",port:0},logLevel:"error"});
await server.listen();
const origin="http://127.0.0.1:"+server.httpServer.address().port;
let browser;
try {
  browser=await chromium.launch({headless:true,executablePath:process.env.MAKERVAULT_CHROMIUM,args:["--no-sandbox"]});
  const beta="3.0.0-beta1", stable="2.9.8";
  const digest="6213d07863a19821557e734b7a17a1fed7d82037f191258782ca30d48f8aa82a";
  for(const width of [390,1440]){
    const page=await browser.newPage({viewport:{width,height:850},hasTouch:width<500});
    let installed=[{version:stable,active:true,source:"official-prusa-flatpak"}];
    let operations=[], calls=[];
    try{
      await page.route("**/*",async route=>{
        const url=new URL(route.request().url());
        if(url.origin!==origin)return route.abort();
        if(url.pathname!=="/api/printing/slicer/engines/operations/")return route.continue();
        if(route.request().method()==="POST"){
          const payload=route.request().postDataJSON();
          calls.push(payload);
          if(payload.action==="update"){
            assert.deepEqual(payload,{engine:"prusaslicer",version:beta,action:"update",release_sha256:digest});
            installed=[...installed,{version:beta,active:false,source:"makervault-reviewed-prusa3"}];
          }else if(payload.action==="activate"){
            assert.deepEqual(payload,{engine:"prusaslicer",version:beta,action:"activate",release_sha256:"0".repeat(64)});
            installed=installed.map(row=>({...row,active:row.version===beta}));
          }else throw new Error("Unexpected operation");
          const operation={id:"op-"+calls.length,engine:"prusaslicer",version:beta,action:payload.action,
            status:"completed",progress:100,message:"Fixture operation complete"};
          operations=[operation,...operations];
          return route.fulfill({status:202,json:{operation}});
        }
        if(url.searchParams.get("view")==="releases")return route.fulfill({json:{
          approved_releases:[{engine:"prusaslicer",version:beta,source:"makervault-reviewed-prusa3",
            bundle_sha256:digest,prerelease:true}],installation_available:true,catalogue_status:"available"}});
        return route.fulfill({json:{installer_configured:true,host_updater_connected:true,can_manage:true,
          installed_versions:{prusaslicer:installed},operations}});
      });
      await page.goto(origin+"/tests/browser/prusa3-engine-manager.html");
      const select=page.getByLabel("PrusaSlicer version",{exact:true});
      const option=select.locator("option").filter({hasText:"MakerVault-reviewed Prusa beta"});
      await option.waitFor({state:"attached"});
      assert.match(await select.inputValue(),/local:2\.9\.8/);
      assert.equal(calls.length,0);
      await select.selectOption("release:"+beta+":"+digest);
      let confirmed=0;
      page.on("dialog",async dialog=>{assert.match(dialog.message(),/PrusaSlicer/);confirmed++;await dialog.accept();});
      await page.getByRole("button",{name:"Install version",exact:true}).click();
      await page.waitForFunction(()=>document.querySelector('select[aria-label="PrusaSlicer version"] option[value="local:3.0.0-beta1"]'));
      assert.equal(calls.length,1);
      assert.equal(installed.find(row=>row.version===stable).active,true);
      assert.equal(installed.find(row=>row.version===beta).active,false);
      await select.selectOption("local:"+beta);
      await page.getByRole("button",{name:"Switch",exact:true}).click();
      assert.equal(calls.length,2);
      assert.equal(confirmed,2);
      console.log(width+"px: same Prusa picker, exact install payload, explicit activation; stable retained");
    }finally{await page.close();}
  }
}finally{await browser?.close();await server.close();}
