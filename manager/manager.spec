# PyInstaller: one self-contained program for each system
import sys
from PyInstaller.utils.hooks import collect_submodules
a = Analysis(['run.py'], pathex=['.'],
    datas=[('momanager/' + f, 'momanager') for f in ('gamedata.json.gz', 'upcase.bin', 'icon.png', 'logo.png', 'tick.png')],
    hiddenimports=collect_submodules('py7zr'),
    excludes=['tkinter', 'unittest', 'pydoc', 'PyQt5.QtNetwork', 'PyQt5.QtQml', 'PyQt5.QtSql', 'PyQt5.QtTest', 'numpy', 'setuptools',
              'PIL._avif', 'PIL.AvifImagePlugin', 'PIL._imagingcms', 'PIL.ImageCms', 'Crypto.PublicKey', 'Crypto.Signature',
              'pip', 'pkg_resources', 'test', 'lib2to3', 'xmlrpc', 'curses', 'IPython', 'olefile', 'pycparser', 'invoke', 'gssapi'])
drop = ('crypto/publickey', '_imagingcms', 'qjpeg', 'qgif', 'qsvg', 'qt5svg', 'waylandclient', 'eglfsdevice', 'wayland', 'opengl32sw', 'd3dcompiler', 'libglesv2', 'libegl.dll', 'qt5quick', 'qt5qml', 'qt5network', 'qt5websockets', 'qt5dbus.dll',
        'translations', 'qwebgl', 'qminimal', 'qoffscreen', 'qtiff', 'qwebp', 'qicns', 'qtga', 'qwbmp', 'qlinuxfb', 'qeglfs', 'qvnc')
keep = lambda t: not any(d in t[0].replace('\\', '/').lower() for d in drop)
a.binaries = [t for t in a.binaries if keep(t)]
a.datas = [t for t in a.datas if keep(t)]
if sys.platform != 'win32':
    # system libraries built for a newer glibc than old distributions have are left to the system
    import re, subprocess
    def old_enough(t):
        src = t[1]
        if not src.startswith(('/usr/lib', '/lib')):
            return True
        out = subprocess.run(['objdump', '-T', src], capture_output=True, text=True).stdout
        v = [tuple(map(int, x.split('.'))) for x in re.findall(r'GLIBC_([0-9.]+)', out)]
        name = os.path.basename(t[0])
        return name.startswith('libxcb-') and (not v or max(v) <= (2, 28))
    import os
    gone = [t[0] for t in a.binaries if not old_enough(t)]
    print('left to the system:', gone)
    a.binaries = [t for t in a.binaries if old_enough(t)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='MisterOperator Manager' if sys.platform == 'win32' else 'MisterOperator_Manager',
    console=False, icon='icon.ico' if sys.platform == 'win32' else None, upx=False, strip=sys.platform != 'win32')
