import os
import sys
import time
import winreg
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from datetime import datetime
from PIL import Image
import io

# 公众号固定宽度
WECHAT_WIDTH = 750

def get_next_file_number(save_dir, is_wechat=False):
    """
    获取保存目录下下一个顺序编号
    :param save_dir: 保存目录
    :param is_wechat: 是否是公众号链接
    :return: 下一个编号
    """
    # 确保目录存在
    os.makedirs(save_dir, exist_ok=True)
    
    # 区分公众号和普通网页的文件名前缀
    prefix = "wechat_article_" if is_wechat else "web_page_"
    suffix = ".png"
    
    # 遍历目录中符合命名规则的文件，提取编号
    file_numbers = []
    for filename in os.listdir(save_dir):
        if filename.startswith(prefix) and filename.endswith(suffix):
            # 提取编号部分（比如wechat_article_5.png → 5）
            num_str = filename[len(prefix):-len(suffix)]
            if num_str.isdigit():
                file_numbers.append(int(num_str))
    
    # 下一个编号：最大编号+1，若无则从1开始
    if file_numbers:
        return max(file_numbers) + 1
    else:
        return 1

def find_system_browser():
    """自动查找系统中已安装的Chrome/Edge浏览器（优先级：Chrome > Edge）"""
    browser_paths = []
    
    # 1. 查找Chrome
    try:
        # Chrome注册表路径
        reg_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path)
        chrome_path = winreg.QueryValue(key, None)
        winreg.CloseKey(key)
        if os.path.exists(chrome_path):
            browser_paths.append(chrome_path)
    except:
        pass

    # 2. 查找Edge
    try:
        # Edge注册表路径
        reg_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path)
        edge_path = winreg.QueryValue(key, None)
        winreg.CloseKey(key)
        if os.path.exists(edge_path):
            browser_paths.append(edge_path)
    except:
        pass

    # 返回第一个找到的浏览器路径
    return browser_paths[0] if browser_paths else None

def capture_single(url, save_dir, log_text):
    """
    截图单个链接（智能识别公众号/普通网页）
    :param url: 网页链接
    :param save_dir: 保存目录
    :param log_text: 日志文本框
    :return: 是否成功
    """
    # 判断是否是公众号链接
    is_wechat = url.startswith("https://mp.weixin.qq.com/")
    log_prefix = "公众号" if is_wechat else "普通网页"
    log_text.insert(tk.END, f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 处理{log_prefix}：{url}\n")
    log_text.see(tk.END)
    log_text.update()

    # 创建保存目录
    os.makedirs(save_dir, exist_ok=True)
    cache_dir = os.path.join(save_dir, "browser_cache")

    # 查找系统浏览器
    browser_path = find_system_browser()
    if not browser_path:
        log_text.insert(tk.END, "❌ 错误：未找到Chrome/Edge浏览器，请先安装Chrome或Edge！\n")
        log_text.update()
        return False

    try:
        with sync_playwright() as p:
            # 启动系统浏览器（兼容Chrome/Edge）
            launch_args = {
                "user_data_dir": cache_dir,
                "headless": False,
                "executable_path": browser_path,
                "args": [
                    "--no-sandbox",          # 禁用沙箱，解决权限问题
                    "--disable-blink-features=AutomationControlled",  # 隐藏自动化标识
                    "--disable-dev-shm-usage",  # 解决内存不足
                    "--ignore-certificate-errors",  # 忽略证书错误
                ],
                "ignore_https_errors": True,
            }
            
            # 公众号：设置固定宽度；普通网页：不设置viewport（全屏自适应）
            if is_wechat:
                launch_args["args"].append(f"--window-size={WECHAT_WIDTH},1080")
                launch_args["viewport"] = {"width": WECHAT_WIDTH, "height": 1080}
            else:
                launch_args["args"].append("--start-maximized")  # 普通网页启动即全屏
                launch_args["viewport"] = None  # 取消viewport限制，自适应页面宽度
            
            browser = p.chromium.launch_persistent_context(**launch_args)
            page = browser.pages[0] if browser.pages else browser.new_page()
            
            # 隐藏webdriver标识（避免微信风控）
            page.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh']});
            """)

            # 重试机制
            retry_count = 2 if is_wechat else 1  # 公众号多一次重试
            success = False
            for i in range(retry_count):
                try:
                    log_text.insert(tk.END, f"  第{i+1}次加载页面...\n")
                    log_text.update()
                    
                    # 访问链接（公众号等待domcontentloaded，普通网页等待load）
                    wait_strategy = "domcontentloaded" if is_wechat else "load"
                    page.goto(url, timeout=30000, wait_until=wait_strategy)
                    
                    # 公众号需要等待核心内容加载，普通网页无需特定等待
                    if is_wechat:
                        page.wait_for_selector("#js_content", timeout=15000)
                        time.sleep(6)  # 给微信页面足够的渲染时间
                    else:
                        time.sleep(3)  # 普通网页等待时间短一些

                    # 滚动加载所有图片
                    total_height = page.evaluate("document.body.scrollHeight")
                    current_height = 0
                    scroll_step = 800 if is_wechat else 1000

                    # 滚动到底部就停止
                    while current_height < total_height:
                        page.evaluate(f"window.scrollTo(0, {current_height})")
                        time.sleep(0.8 if is_wechat else 0.5)
                        current_height += scroll_step
                        # 检查是否已经滚动到底部
                        if current_height >= total_height:
                            # 滚动到最底部确保所有内容加载
                            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                            time.sleep(0.5)
                            break
                        total_height = page.evaluate("document.body.scrollHeight")

                    # 隐藏fixed/sticky定位元素，防止截图时重复出现
                    page.evaluate("""
                        document.querySelectorAll('*').forEach(el => {
                            const style = getComputedStyle(el);
                            if (style.position === 'fixed' || style.position === 'sticky') {
                                el.style.setProperty('display', 'none', 'important');
                            }
                        });
                    """)

                    # 获取最终页面尺寸
                    final_height = page.evaluate("document.body.scrollHeight")
                    viewport_height = page.evaluate("window.innerHeight")
                    page_width = page.evaluate("document.body.scrollWidth")

                    # 手动分屏截图拼接，避免Playwright full_page在超长页面首尾重复的bug
                    screenshots = []
                    scroll_y = 0
                    while scroll_y < final_height:
                        page.evaluate(f"window.scrollTo(0, {scroll_y})")
                        time.sleep(0.3)
                        img_bytes = page.screenshot(type="png")
                        screenshots.append(Image.open(io.BytesIO(img_bytes)))
                        scroll_y += viewport_height

                    # 拼接所有截图
                    if screenshots:
                        total_img_height = 0
                        img_width = screenshots[0].width
                        # 计算实际总高度：前N-1张完整 + 最后一张只取剩余部分
                        for i, img in enumerate(screenshots):
                            if i < len(screenshots) - 1:
                                total_img_height += img.height
                            else:
                                # 最后一屏可能有重叠，只取实际剩余的像素
                                remaining = final_height - viewport_height * i
                                # 按比例换算为图片像素
                                scale = img.height / viewport_height
                                last_crop_height = int(remaining * scale)
                                if last_crop_height <= 0 or last_crop_height > img.height:
                                    last_crop_height = img.height
                                total_img_height += last_crop_height

                        merged = Image.new("RGB", (img_width, total_img_height))
                        y_offset = 0
                        for i, img in enumerate(screenshots):
                            if i < len(screenshots) - 1:
                                merged.paste(img, (0, y_offset))
                                y_offset += img.height
                            else:
                                # 最后一张裁剪掉顶部重叠部分
                                crop_top = img.height - last_crop_height
                                cropped = img.crop((0, crop_top, img.width, img.height))
                                merged.paste(cropped, (0, y_offset))

                    # 生成按顺序编号的截图文件名
                    next_num = get_next_file_number(save_dir, is_wechat)
                    prefix = "wechat_article_" if is_wechat else "web_page_"
                    screenshot_name = f"{prefix}{next_num}.png"
                    screenshot_path = os.path.join(save_dir, screenshot_name)

                    # 保存拼接后的截图
                    merged.save(screenshot_path, "PNG")

                    log_text.insert(tk.END, f"✅ 截图成功：{screenshot_path}\n")
                    success = True
                    break

                except Exception as e:
                    log_text.insert(tk.END, f"❌ 第{i+1}次失败：{str(e)}\n")
                    time.sleep(2)

            # 关闭浏览器
            browser.close()
            return success

    except Exception as e:
        log_text.insert(tk.END, f"❌ 程序异常：{str(e)}\n")
        log_text.update()
        return False

def batch_capture(urls, save_dir, log_text, root, start_btn):
    """批量截图核心逻辑（含按钮状态控制）"""
    success_num = 0
    fail_num = 0

    # 禁用按钮并更新提示
    start_btn.config(state=tk.DISABLED, text="截图中...")
    start_btn.tooltip_text = "正在批量截图，请稍候..."
    root.update()

    # 遍历所有URL
    for url in urls:
        url = url.strip()
        if not url:
            continue
        if capture_single(url, save_dir, log_text):
            success_num += 1
        else:
            fail_num += 1

    # 恢复按钮状态
    log_text.insert(tk.END, f"\n=== 批量截图完成 ===")
    log_text.insert(tk.END, f"\n✅ 成功：{success_num} 个 | ❌ 失败：{fail_num} 个\n")
    start_btn.config(state=tk.NORMAL, text="开始截图")
    start_btn.tooltip_text = "点击开始批量截图（支持公众号/普通网页）"
    root.update()

def select_save_directory(entry):
    """选择保存目录"""
    dir_path = filedialog.askdirectory(title="选择截图保存目录")
    if dir_path:
        entry.delete(0, tk.END)
        entry.insert(0, dir_path)

def start_screenshot_task(url_text, dir_entry, log_text, root, start_btn):
    """点击开始按钮的回调（仅校验非空，不再限制URL格式）"""
    # 获取输入的URL列表
    url_content = url_text.get("1.0", tk.END).strip()
    if not url_content:
        messagebox.showwarning("输入提示", "请至少输入一个网页URL！")
        return
    urls = url_content.split("\n")

    # 获取保存目录
    save_dir = dir_entry.get().strip()
    if not save_dir:
        messagebox.showwarning("路径提示", "请选择截图保存目录！")
        return

    # 异步执行截图（避免UI卡死）
    root.after(100, lambda: batch_capture(urls, save_dir, log_text, root, start_btn))

# 提示工具类
class ToolTip:
    def __init__(self, widget, text="提示信息"):
        self.widget = widget
        self.text = text
        self.tooltip = None
        self.widget.bind("<Enter>", self.show_tooltip)
        self.widget.bind("<Leave>", self.hide_tooltip)

    def show_tooltip(self, event=None):
        """显示提示框"""
        x, y, _, _ = self.widget.bbox("insert")
        x += self.widget.winfo_rootx() + 25
        y += self.widget.winfo_rooty() + 25

        self.tooltip = tk.Toplevel(self.widget)
        self.tooltip.wm_overrideredirect(True)  # 无边框
        self.tooltip.wm_geometry(f"+{x}+{y}")

        # 提示框样式
        label = ttk.Label(
            self.tooltip,
            text=self.widget.tooltip_text if hasattr(self.widget, 'tooltip_text') else self.text,
            background="#ffffe0",
            relief="solid",
            borderwidth=1,
            padding=(5, 2)
        )
        label.pack()

    def hide_tooltip(self, event=None):
        """隐藏提示框"""
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

def create_main_ui():
    """创建主界面"""
    root = tk.Tk()
    root.title("网页批量截图工具（公众号/普通网页通用）")
    root.geometry("850x750")
    root.resizable(False, False)

    # 样式配置
    style = ttk.Style(root)
    style.configure("TLabel", font=("微软雅黑", 10))
    style.configure("TEntry", font=("微软雅黑", 10))
    style.configure("TButton", font=("微软雅黑", 10))

    # ========== URL输入区域 ==========
    ttk.Label(root, text="网页URL（一行一个）：").place(x=20, y=20, width=180, height=30)
    url_text = tk.Text(root, font=("微软雅黑", 10), wrap=tk.WORD)
    url_text.place(x=20, y=55, width=800, height=220)
    # 默认示例（公众号+普通网页）
    # url_text.insert(tk.END, "https://mp.weixin.qq.com/s/YFFApDpUgFx7ias1xldEVQ\n")
    # url_text.insert(tk.END, "https://www.baidu.com")

    # ========== 保存目录区域 ==========
    ttk.Label(root, text="截图保存目录：").place(x=20, y=290, width=180, height=30)
    dir_entry = ttk.Entry(root, font=("微软雅黑", 10))
    dir_entry.place(x=20, y=325, width=680, height=30)
    # 默认保存到桌面
    default_dir = os.path.join(os.path.expanduser("~"), "Desktop", "网页批量截图")
    dir_entry.insert(0, default_dir)

    # 选择目录按钮
    dir_btn = ttk.Button(root, text="选择目录")
    dir_btn.tooltip_text = "选择截图保存的文件夹"
    dir_btn.config(command=lambda: select_save_directory(dir_entry))
    dir_btn.place(x=710, y=325, width=110, height=30)
    ToolTip(dir_btn)

    # ========== 开始截图按钮 ==========
    start_btn = ttk.Button(root, text="开始截图")
    start_btn.tooltip_text = "点击开始批量截图（支持公众号/普通网页）"
    start_btn.config(command=lambda: start_screenshot_task(url_text, dir_entry, log_text, root, start_btn))
    start_btn.place(x=370, y=380, width=110, height=40)
    ToolTip(start_btn)

    # ========== 日志区域 ==========
    ttk.Label(root, text="运行日志：").place(x=20, y=440, width=180, height=30)
    log_text = tk.Text(root, font=("微软雅黑", 9), wrap=tk.WORD)
    log_text.place(x=20, y=475, width=800, height=250)
    # 初始日志（更新说明）
    log_text.insert(tk.END, "=== 网页批量截图工具（公众号/普通网页通用）===\n")
    log_text.insert(tk.END, "1. 每行输入一个网页URL（支持公众号/任意网页）\n")
    log_text.insert(tk.END, "2. 选择截图保存目录（默认桌面「网页批量截图」）\n")
    log_text.insert(tk.END, "📌 公众号：750px固定宽度，文件名wechat_article_1.png\n")
    log_text.insert(tk.END, "📌 普通网页：全屏自适应宽度，文件名web_page_1.png\n\n")

    # 日志滚动条
    log_scroll = ttk.Scrollbar(log_text)
    log_scroll.pack(side=tk.RIGHT, fill=tk.Y)
    log_text.config(yscrollcommand=log_scroll.set)
    log_scroll.config(command=log_text.yview)

    # 启动主循环
    root.mainloop()

if __name__ == "__main__":
    # 检查依赖（首次运行自动安装）
    try:
        import playwright
    except ImportError:
        messagebox.showinfo("依赖安装", "正在安装Playwright依赖，请稍候...")
        os.system(f'"{sys.executable}" -m pip install playwright>=1.44.0')
    try:
        from PIL import Image
    except ImportError:
        messagebox.showinfo("依赖安装", "正在安装Pillow依赖，请稍候...")
        os.system(f'"{sys.executable}" -m pip install Pillow')
    create_main_ui()