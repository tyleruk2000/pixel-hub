import { expect, test } from "./helpers.ts";

test("choose a companion, download its animation and play a GIF on one display",async({page,consoleErrors})=>{
  await page.setViewportSize({width:360,height:800});
  await page.goto("/devices");
  await expect(page.getByRole("heading",{name:"Devices",exact:true})).toBeVisible();
  const response=await page.request.post("/api/targets/virtual",{data:{name:"Studio test",profile:"led-128x64"}});
  const {id}=await response.json() as {id:string};
  const path="/api/targets/"+id;
  let key="";
  try {
    await page.goto("/apps/pets?screen="+id);
    await page.getByRole("button",{name:/axolotl/i}).click();
    await page.getByRole("button",{name:"Play sample"}).click();
    const pending=page.waitForEvent("download");
    await page.getByRole("link",{name:/Save GIF/}).click();
    expect((await pending).suggestedFilename()).toContain("axolotl");
    await page.getByRole("button",{name:"Save for this display"}).click();
    await expect(page.getByText("Saved for this display only.")).toBeVisible();
    await page.goto("/apps/pixel_studio?screen="+id);
    const picker=page.getByLabel("Art library");
    await expect(picker).toBeEnabled();
    await page.getByLabel("Add photo or GIF").setInputFiles({
      name:"lamp.gif",mimeType:"image/gif",
      buffer:Buffer.from("R0lGODlhCAAGAIEAAP8AAAAAAAAAAAAAACH5BAAKAAAALAAAAAAIAAYAAAgOAAEIHEiwoMGDCBMODAgAIfkEARQAAQAsAAAAAAgABgCBAAD/AAAAAAAAAAAACA4AAQgcSLCgwYMIEw4MCAA7","base64"),
    });
    await expect(picker).not.toHaveValue("");
    key=await picker.inputValue();
    await expect(page.getByRole("img",{name:"lamp.gif"})).toHaveJSProperty("naturalWidth",192);
    await page.getByRole("button",{name:"Save for this display"}).click();
    await expect(page.getByText("Saved for this display only.")).toBeVisible();
    await page.reload();
    await expect(picker).toHaveValue(key);
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(360);
    expect(await (await page.request.get("/api/apps/pixel_studio")).json()).toMatchObject({config:{asset:""}});
  } finally {
    await page.goto("/devices");
    await page.request.delete(path,{data:{}});
    if(key) await page.request.delete("/api/studio/media/"+key,{data:{}});
  }
  expect(consoleErrors).toEqual([]);
});

test("a valley issue records residents and a recap can be explicitly erased",async({page,consoleErrors})=>{
  await page.goto("/?screen=main");
  const panel=page.getByRole("region",{name:"PixelHub Wrapped"});
  await panel.getByRole("button",{name:"Start my recap"}).click();
  await expect(panel.getByText("Most sampled apps across displays")).toBeVisible();
  await expect(panel.getByText(/1 check$/)).toBeVisible();
  page.once("dialog",dialog=>{void dialog.accept();});
  await panel.getByRole("button",{name:"Erase history"}).click();
  await expect(panel.getByRole("button",{name:"Start my recap"})).toBeVisible();
  expect((await page.request.get("/api/display/frame.png?app=valley")).ok()).toBeTruthy();
  await page.goto("/apps/valley?screen=main");
  const book=page.getByRole("region",{name:"The Valley Gazette"});
  await expect(book).toContainText("6 residents");
  await book.locator("summary:has(strong)").first().click();
  await expect(book.getByText(/Wants to/).first()).toBeVisible();
  expect(consoleErrors).toEqual([]);
});
