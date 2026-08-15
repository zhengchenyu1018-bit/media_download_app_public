# Download Web Media（网页媒体下载工具）

A small local web app for downloading web videos and public shared-link images from a pasted URL.
一个小型本地网页工具，只需粘贴链接，就能下载网络视频和公开分享链接中的图片。

> 💡 **What is this? / 这是什么？**
> This is a program that runs on your own computer (not on someone else's server). You paste a video or image link into it, and it saves the file to your computer.
> 这是一个运行在**你自己电脑上**的程序（不是别人的服务器）。你把视频或图片的网址粘贴进去，它就会把文件保存到你的电脑里。

---

## Setup（安装准备）

> 💡 **Before you start / 开始之前**
> You need [Python](https://www.python.org/downloads/) installed on your computer first. If you type `python3 --version` in your terminal and see a version number, you're ready.
> 你需要先在电脑上安装好 [Python](https://www.python.org/downloads/)。在终端（Terminal）里输入 `python3 --version`，如果显示出版本号，就说明已经装好了。

Open a terminal, go to the project folder, and run:
打开终端，进入项目文件夹，然后依次运行：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

> 💡 **What do these commands do? / 这两行命令在做什么？**
> - The first line creates a "virtual environment" — think of it as a clean, separate toolbox just for this project, so it doesn't mix with other Python programs on your computer.
>   第一行是创建一个"虚拟环境"——你可以把它理解成一个专门给这个项目用的、干净独立的工具箱，不会和你电脑上其他 Python 程序混在一起。
> - The second line installs everything this project needs to run (listed in `requirements.txt`) into that toolbox.
>   第二行是把这个项目运行所需要的全部工具（写在 `requirements.txt` 文件里）安装到那个工具箱中。

---

## Run（运行程序）

```bash
.venv/bin/python server.py
```

Then open this address in your web browser:
然后在浏览器里打开这个网址：

```text
http://127.0.0.1:8080
```

> 💡 This address only works on your own computer — it's not a public website, and no one else can visit it.
> 这个网址只能在你自己的电脑上打开——它不是一个公开网站，别人访问不了。

Downloaded files are saved in the `downloads/` folder (inside the project folder).
下载好的文件会保存在项目文件夹里的 `downloads/` 文件夹中。

> ⚠️ **Important / 重要提示**
> Only download videos that you own, have permission to download, or are allowed to download under the website's terms of service.
> 请只下载你自己拥有版权、获得授权、或该网站服务条款允许下载的视频。

---

## Desktop app (Mac and Windows)（桌面应用版：Mac 和 Windows）

`desktop.py` packages the same tool into a regular desktop app window (using a library called pywebview), so it feels like a normal program instead of something you run from the terminal. There's no invitation gate — anyone who has the app can open and use it.
`desktop.py` 把同一个工具打包成一个普通的桌面应用窗口（使用一个叫 pywebview 的工具库），这样它看起来就像一个正常的电脑软件，而不是需要从终端启动的东西。这个版本没有邀请码限制——任何拿到这个应用的人都能直接打开使用。

- Files are saved to `~/Downloads/Video Downloads` (a folder inside your normal Downloads folder).
  文件会保存在 `~/Downloads/Video Downloads`（也就是你系统"下载"文件夹里的一个子文件夹）。
- `ffmpeg` (a tool needed to process video/audio) is bundled in automatically via `imageio-ffmpeg`, so users don't need to install anything extra.
  处理视频/音频所需的工具 `ffmpeg` 已经通过 `imageio-ffmpeg` 自动打包进去了，使用者不需要额外安装任何东西。
- Every user downloads using their own internet connection (IP address) and their own browser's saved logins (cookies) — nothing is shared between users.
  每个使用者下载时用的都是自己的网络（IP 地址）和自己浏览器里保存的登录信息（cookies）——不同使用者之间互不共享数据。

### Run from source（从源代码运行）

```bash
.venv/bin/python -m pip install -r requirements-desktop.txt
.venv/bin/python desktop.py
```

### Build installables（打包成安装包）

> 💡 "Build" here means turning the code into a ready-to-click app file (like a `.app` or `.exe`) that anyone can install, without needing Python or a terminal.
> 这里的"打包（Build）"指的是把代码变成一个可以直接双击安装的应用文件（比如 `.app` 或 `.exe`），使用者不需要装 Python，也不需要用终端。

- **macOS**（需要在 Mac 电脑上操作）: `packaging/build_mac.sh` → produces `dist/Download Web Media.app`
- **Windows**（需要在 Windows 电脑上操作）: `packaging\build_windows.bat` → produces `dist\Download Web Media.exe`
- **Both at once / 一次性打包两个平台**: use the `Build desktop apps` GitHub Actions workflow (`.github/workflows/build-desktop.yml`). This automatically builds versions for Apple Silicon Macs, Intel Macs, and Windows. Run it from the repo's "Actions" tab on GitHub, or by pushing a tag like `v1.0`.
  使用 GitHub Actions 里的 `Build desktop apps` 工作流（文件在 `.github/workflows/build-desktop.yml`）。它会自动构建出 Apple Silicon Mac、Intel Mac 和 Windows 三个版本。可以在 GitHub 仓库的 "Actions" 标签页里手动运行，或者推送一个类似 `v1.0` 的版本标签（tag）来自动触发。

### About security warnings（关于安全警告）

The apps are **unsigned**, meaning they don't carry a paid developer certificate that proves who made them. This is normal for small/independent projects, but it means your computer will show a warning the first time you open the app:
这些应用是**未签名**的，也就是说它们没有付费的开发者证书来证明"这是谁做的"。这对小型/独立项目来说很常见，但意味着你的电脑在第一次打开时会弹出警告：

- **On macOS**: right-click the app → choose "Open" (instead of double-clicking), or run `xattr -d com.apple.quarantine` on it in the terminal.
  **在 macOS 上**：右键点击应用 → 选择"打开"（而不是直接双击），或者在终端里对它运行 `xattr -d com.apple.quarantine` 命令来解除警告。
- **On Windows**: you'll see a "Windows protected your PC" (SmartScreen) message — click "More info" then "Run anyway".
  **在 Windows 上**：会看到"Windows 已保护你的电脑"（SmartScreen）提示——点击"更多信息"，再点击"仍要运行"即可。

For wide, public distribution (so users don't see this warning), the developer would need to pay for and set up official code signing (an Apple Developer ID with notarization on macOS, or an Authenticode certificate on Windows).
如果要大规模公开发布（让用户不再看到这个警告），开发者需要付费申请并配置正式的代码签名（macOS 上是 Apple 开发者账号 + 公证，Windows 上是 Authenticode 证书）。

---

## Vercel（部署到 Vercel 云平台）

> 💡 Vercel is a cloud platform that can host and run this app on the internet for you, instead of just on your own computer.
> Vercel 是一个云平台，可以帮你把这个应用托管、运行在互联网上，而不只是在你自己的电脑上跑。

The project includes a Vercel-compatible WSGI `app` (exported from `api/index.py`), and `vercel.json` tells Vercel how to route requests to it.
项目里已经包含了兼容 Vercel 的 WSGI `app`（从 `api/index.py` 导出），`vercel.json` 文件告诉 Vercel 该如何把请求转发给它。

> 💡 WSGI is just a standard way for Python web apps to talk to a web server — you don't need to understand the details to use this project.
> WSGI 只是 Python 网页程序和网络服务器之间沟通的一种标准方式——使用这个项目并不需要理解它的技术细节。

**Notes / 注意事项：**

- Browser-cookie downloads (for content that requires being logged in) only work when running **locally on your own computer**, because Vercel's servers cannot read the cookies saved in your personal browser.
  需要登录才能下载的内容（依赖浏览器 cookies）只有在**你自己电脑本地运行**时才有效，因为 Vercel 的服务器读取不到你个人浏览器里保存的 cookies。
- Storage on Vercel is **temporary** — downloaded files may be deleted automatically. For production use with larger downloads, add persistent (permanent) storage such as Vercel Blob or another cloud storage service.
  Vercel 上的存储空间是**临时的**——下载的文件可能会被自动清除。如果要用于正式生产环境、下载较大的文件，需要额外接入永久存储服务，比如 Vercel Blob 或其他对象存储服务。
- On Vercel, the "Compatible" mode is the safest option for YouTube downloads, because it avoids some `ffmpeg` merging requirements that Vercel's environment may not fully support.
  在 Vercel 上，"Compatible（兼容）"模式是下载 YouTube 视频最安全的选项，因为它避免了一些 Vercel 环境可能无法完全支持的 `ffmpeg` 合并步骤。

---

## Google Cloud Run（部署到 Google Cloud Run）

> 💡 Cloud Run is Google's cloud platform for running containerized apps. A "container" (via Docker) packages your app plus everything it needs to run, so it works the same way anywhere.
> Cloud Run 是 Google 提供的云平台，用来运行"容器化"的应用。"容器"（通过 Docker 技术）把你的应用和它运行所需要的一切都打包在一起，这样它在任何地方运行的效果都是一样的。

This project includes a `Dockerfile` (the recipe for building that container) for Google Cloud Run. The container listens on the `PORT` environment variable and stores temporary downloads in `/tmp/video-downloads`.
项目里已经包含了一个 `Dockerfile`（也就是构建容器的"配方"），可以直接用于 Google Cloud Run。这个容器通过 `PORT` 环境变量来确定监听端口，临时下载的文件会存放在 `/tmp/video-downloads`。

Deploy from this repository with:
在这个代码仓库里运行以下命令即可部署：

```bash
gcloud run deploy video-download-app \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 2Gi \
  --cpu 2 \
  --timeout 900
```

> ⚠️ Cloud Run storage is **temporary**. Downloaded files can disappear when an instance restarts. If you need files to stay saved permanently, add Google Cloud Storage.
> ⚠️ Cloud Run 的存储空间是**临时的**。当实例重启时，下载的文件可能会消失。如果需要永久保存文件，请额外接入 Google Cloud Storage。

---

## Compute Engine VM（部署到常驻虚拟机）

> 💡 A "VM" (virtual machine) is like a full, always-on computer running in the cloud — unlike Cloud Run or Vercel, it doesn't shut down or clear its storage between uses, so it's a good fit for supporting browser-cookie downloads reliably.
> "虚拟机（VM）"就像一台一直开着、运行在云端的完整电脑——和 Cloud Run 或 Vercel 不同，它不会在使用间隙关机或清空存储，所以更适合稳定地支持依赖浏览器 cookies 的下载功能。

The app can run on a persistent (always-on) VM with full browser-cookie support.
这个应用可以运行在一台持续在线的虚拟机上，并完整支持浏览器 cookies 功能。

- Set `HOST=0.0.0.0` so the VM can accept traffic from outside (not just from itself).
  设置 `HOST=0.0.0.0`，这样虚拟机才能接受来自外部的访问请求（而不只是自己访问自己）。
- Set `APP_USERNAME` and `APP_PASSWORD` to protect the downloader with a username/password login (HTTP Basic Auth), so random strangers on the internet can't use your downloader.
  设置 `APP_USERNAME` 和 `APP_PASSWORD`，为这个下载工具加上用户名/密码登录保护（HTTP Basic Auth 认证），防止陌生人在网上随意使用你的下载工具。

Example service environment（环境变量配置示例）:

```text
HOST=0.0.0.0
PORT=8080
DOWNLOAD_DIR=/opt/video-download-app/downloads
APP_USERNAME=admin
APP_PASSWORD=change-this-password
```

> ⚠️ Remember to change `change-this-password` to your own strong password before deploying.
> ⚠️ 部署前请务必把 `change-this-password` 改成你自己的强密码。
