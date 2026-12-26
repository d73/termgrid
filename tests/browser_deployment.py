"""Check the deployment dialog against a delayed desktop bridge in headless Chrome."""

from pathlib import Path

from playwright.sync_api import sync_playwright


def exercise():
    static = Path(__file__).resolve().parents[1] / "static"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(4000)
        page.route("https://desktop.test/", lambda route: route.fulfill(
            content_type="text/html", body='<div class="tabs"></div><button data-action="add-workspace"></button>'))
        for name in ("desktop.js", "deployment.js"):
            page.route("https://desktop.test/" + name, lambda route: route.fulfill(
                path=static / route.request.url.split("/")[-1], content_type="text/javascript"))
        page.goto("https://desktop.test/#desktop=builder")
        page.evaluate("""async () => {
          const { desktopWorkspace, workspaceInputStatus } = await import('/desktop.js');
          const { deployWithProgress } = await import('/deployment.js');
          const builder = {id:'builder', name:'Builder'};
          const bots = {id:'bots', name:'Bots', layout:{a:{}, b:{}}};
          const panes = [{id:'a', title:'A', status:'running'}, {id:'b', title:'B', status:'running'}];
          const state = {settings:{workspaces:[builder,bots], activeWorkspaceId:'bots'}};
          const bridge = new EventTarget();
          window.chrome ??= {}; window.chrome.webview = bridge;
          window.receive = data => bridge.dispatchEvent(new MessageEvent('message', {data}));
          bridge.postMessage = msg => { window.request = msg; };
          const host = desktopWorkspace(document.querySelector('.tabs'), state);
          receive({teamTabs:true, deploymentReady:true, order:['builder','bots'], detached:[]});
          const ui = {request: async () => ({instance:'x', rows:[{status:'Done'}]})};
          window.start = () => {
            window.done = deployWithProgress(ui, {confirm:{deployment:[{label:'Start Bots'}],
              instance:'x',incoming:'Example'}}, report => host.teamTabs(state,builder,report));
          };
          window.report = ready => {
            const deployment = request.deployment;
            receive({deployment, loading:'bots'});
            receive({deployment, result:{target:'bots',
              ...workspaceInputStatus(bots,panes,id => ready || id === 'a')}});
          };
          start();
        }""")
        panel = page.locator("dialog.deployment")
        panel.get_by_text("Load Bots workspace", exact=True).wait_for()
        page.evaluate("report(false)")
        assert "1 of 2 panes ready" in panel.inner_text()
        assert "Waiting for B" in panel.locator("pre").text_content()
        page.evaluate("report(true); receive({deployment:'old',finished:true})")
        assert "2 of 2 panes ready" in panel.inner_text()
        assert panel.locator("section b").last.inner_text() == "Running"
        page.evaluate("receive({deployment:request.deployment,finished:true})")
        panel.wait_for(state="detached")
        assert not panel.count()
        page.evaluate("start()")
        panel.get_by_text("Load Bots workspace", exact=True).wait_for()
        page.evaluate("report(false); receive({deployment:request.deployment,finished:true,failure:'Timeout'})")
        panel.get_by_text("Timeout").wait_for()
        assert "Failed" in panel.inner_text()
        panel.get_by_role("button", name="Close").click()
        assert page.evaluate("done.catch(error => error.message)") == "Timeout"
        browser.close()


if __name__ == "__main__":
    exercise()
