/**
 * V2 多用户：注册 / 登录 / 游客 / 归属隔离 / 管理员页 / 站点开关。
 *
 * 跑在 auth_mode=multi_user 的真实后端上（临时库），验的是「用户能看见
 * 的边界」：注册后进作品库、游客有独立空间、管理页能看到账号与项目、
 * 关掉开关后登录页真的少了入口。
 */
'use strict'

const { runSpec, openPage } = require('../lib/harness.cjs')

const ACCOUNT = { username: 'alice', password: 'secret123' }
const ADMIN = { username: 'admin', password: 'admin123' }
const PROJECT_TITLE = '爱丽丝的雨夜书店'

async function login(page, base, account) {
  await page.goto(base + '/login')
  await page.getByText('登录后继续写作').waitFor()
  await page.locator('#auth-username').fill(account.username)
  await page.locator('#auth-password').fill(account.password)
  await page.locator('button[type=submit]').click()
  await page.waitForURL(base + '/')
}

runSpec(
  'accounts',
  async ({ base, browser, checks }) => {
    const { check } = checks

    // --- 爱丽丝：注册 → 空作品库 -------------------------------------------
    const aliceContext = await browser.newContext()
    const aliceView = await openPage(aliceContext)
    const page = aliceView.page

    await page.goto(base + '/')
    await page.waitForURL('**/login')
    check('未登录被重定向到登录页', page.url().endsWith('/login'))
    // 站点标题来自 /auth/site 的异步响应；取瞬时可见性会变成「测网络快慢」。
    // 这里按「8 秒内出现」判定，超时才失败。
    await page
      .getByText('故事编织机', { exact: true })
      .first()
      .waitFor({ timeout: 8000 })
    check('登录页显示站点标题', true)

    await page.getByRole('button', { name: '注册', exact: true }).click()
    await page.locator('#auth-username').fill(ACCOUNT.username)
    await page.locator('#auth-password').fill(ACCOUNT.password)
    await page.getByRole('button', { name: '注册并进入' }).click()
    await page.waitForURL(base + '/')
    await page.getByText(ACCOUNT.username, { exact: true }).first().waitFor()
    check('注册后进入作品库', page.url().replace(/\/$/, '') === base)
    check('右上角显示当前账号', true)
    await page.getByText('还没有项目').waitFor()
    check('作品库为空', true)

    // --- 新建项目（真实 UI） -----------------------------------------------
    await page.getByRole('button', { name: '新建项目' }).first().click()
    await page.locator('#new-project-title').fill(PROJECT_TITLE)
    await page.getByRole('button', { name: '创建并进入设置' }).click()
    await page.waitForURL(/\/projects\/[^/]+\/setup$/)
    check('新建项目后进入设置页', /\/setup$/.test(page.url()))

    // --- 管理员：登录 → 看到账号与项目 --------------------------------------
    const adminContext = await browser.newContext()
    const adminView = await openPage(adminContext)
    const adminPage = adminView.page
    await login(adminPage, base, ADMIN)

    await adminPage.goto(base + '/admin')
    await adminPage.getByText('站点管理', { exact: true }).first().waitFor()
    check('管理页可见', adminPage.url().endsWith('/admin'))
    await adminPage.locator('table').getByText(ACCOUNT.username).first().waitFor()
    check('账号列表包含新注册用户', true)

    // 作品入口在账号行内：展开后在行下直接看到该账号的项目。
    await adminPage
      .getByRole('button', { name: `查看 ${ACCOUNT.username} 的作品` })
      .click()
    await adminPage.getByText('该账号的作品（1）').waitFor()
    await adminPage.locator('table').getByText(PROJECT_TITLE).first().waitFor()
    check('账号行内可展开该账号的作品', true)

    await adminPage.getByRole('button', { name: '全部项目' }).click()
    await adminPage.locator('table').getByText(PROJECT_TITLE).first().waitFor()
    check('全部项目里能看到新项目', true)

    // --- 运行状态：观测面板真的渲染出后端数据 --------------------------------
    await adminPage.getByRole('button', { name: '运行状态' }).click()
    await adminPage.getByText('模型调用 · 最近 24 小时').waitFor({ timeout: 8000 })
    check('运行状态显示模型调用窗口', true)
    await adminPage.getByText('台账同步任务').waitFor({ timeout: 8000 })
    check('运行状态显示台账任务', true)

    // --- 游客：独立空间，不能进管理页 --------------------------------------
    const guestContext = await browser.newContext()
    const guestView = await openPage(guestContext)
    const guestPage = guestView.page
    await guestPage.goto(base + '/login')
    await guestPage.getByRole('button', { name: '以游客身份试用' }).click()
    await guestPage.waitForURL(base + '/')
    await guestPage.getByText('游客', { exact: true }).first().waitFor()
    check('游客进入作品库', true)
    await guestPage.getByText('还没有项目').waitFor()
    check('游客作品库与注册用户隔离', true)

    await guestPage.goto(base + '/admin')
    await guestPage.getByText('需要管理员权限').waitFor()
    check('游客打不开管理页', true)

    // --- 站点开关：关掉游客入口 --------------------------------------------
    await adminPage.getByRole('button', { name: '站点设置' }).click()
    const guestSwitch = adminPage.getByLabel('游客登录')
    await guestSwitch.waitFor()
    // 受控 checkbox：点击后要等 PUT 完成、查询失效重取，React 才会渲染成
    // 未勾选。Playwright 的 uncheck() 会在点击瞬间校验状态，因此会误报
    // 「点击没有改变状态」。这里显式等 DOM 真正变成未勾选。
    const boxHandle = await guestSwitch.elementHandle()
    await guestSwitch.click()
    await adminPage.waitForFunction(
      (el) => el instanceof HTMLInputElement && !el.checked,
      boxHandle,
      { timeout: 8000 },
    )
    await adminPage.getByRole('button', { name: '保存' }).click()
    await adminPage.getByText('已保存').waitFor({ timeout: 8000 })

    const anonContext = await browser.newContext()
    const anonView = await openPage(anonContext)
    const anonPage = anonView.page
    await anonPage.goto(base + '/login')
    await anonPage.getByText('登录后继续写作').waitFor()
    check(
      '关闭后登录页没有游客入口',
      (await anonPage.getByRole('button', { name: '以游客身份试用' }).count()) === 0,
    )

    check(
      '注册用户端 console 无错误',
      aliceView.unexpectedConsole().length === 0,
      aliceView.unexpectedConsole().join(' | '),
    )
    check(
      '管理端 console 无错误',
      adminView.unexpectedConsole().length === 0,
      adminView.unexpectedConsole().join(' | '),
    )
    check(
      '游客端 console 无错误',
      guestView.unexpectedConsole().length === 0,
      guestView.unexpectedConsole().join(' | '),
    )
    check(
      '未登录端 console 无错误',
      anonView.unexpectedConsole().length === 0,
      anonView.unexpectedConsole().join(' | '),
    )
    check(
      '无失败请求',
      [aliceView, adminView, guestView, anonView].every(
        (view) => view.failedRequests.length === 0,
      ),
      [aliceView, adminView, guestView, anonView]
        .flatMap((view) => view.failedRequests)
        .join(' | '),
    )

    await aliceContext.close()
    await adminContext.close()
    await guestContext.close()
    await anonContext.close()
  },
  {
    env: {
      STORYWEAVER_AUTH_MODE: 'multi_user',
      STORYWEAVER_ADMIN_USERNAME: 'admin',
      STORYWEAVER_ADMIN_PASSWORD: 'admin123',
    },
  },
)
