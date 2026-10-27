"""
Install / Uninstall right-click folder context menu entry for Folder Contact Sheet.
Must be run as Administrator.

Usage:
    python install_contact_sheet_menu.py install
    python install_contact_sheet_menu.py uninstall
"""
import sys
import os
import winreg
import ctypes

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONVERTER_SCRIPT = os.path.join(SCRIPT_DIR, "folder_contact_sheet.py")

MENU_NAME = "Make Contact Sheet Movie"
REG_KEY_NAME = "FolderContactSheet"
FOLDER_KEY_PATH = f"Directory\\shell\\{REG_KEY_NAME}"

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

def install():
    command = f'"{sys.executable}" "{CONVERTER_SCRIPT}" "%1"'
    try:
        key = winreg.CreateKey(winreg.HKEY_CLASSES_ROOT, FOLDER_KEY_PATH)
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_NAME)
        winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, "imageres.dll,-1005")
        winreg.CloseKey(key)
        cmd_key = winreg.CreateKey(winreg.HKEY_CLASSES_ROOT, FOLDER_KEY_PATH + "\\command")
        winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command)
        winreg.CloseKey(cmd_key)
        print(f"  Registered: Folder")
    except PermissionError:
        print(f"  FAILED (access denied): Folder")
    except Exception as e:
        print(f"  FAILED: Folder -> {e}")

    print(f"\nDone! Context menu entry installed.")
    print("Note: On Windows 11, right-click -> 'Show more options' to see classic menu entries.")

def uninstall():
    try:
        winreg.DeleteKey(winreg.HKEY_CLASSES_ROOT, FOLDER_KEY_PATH + "\\command")
        winreg.DeleteKey(winreg.HKEY_CLASSES_ROOT, FOLDER_KEY_PATH)
        print(f"  Removed: Folder")
    except FileNotFoundError:
        print(f"  Not found (already removed): Folder")
    except Exception as e:
        print(f"  FAILED: Folder -> {e}")

    print(f"\nDone! Context menu entry removed.")

def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("install", "uninstall"):
        print("Usage:")
        print("  python install_contact_sheet_menu.py install")
        print("  python install_contact_sheet_menu.py uninstall")
        sys.exit(1)

    action = sys.argv[1]

    if not is_admin():
        print("Relaunching as Administrator...")
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, f'"{os.path.abspath(__file__)}" {action}', None, 1
        )
        sys.exit(0)

    print(f"{'Installing' if action == 'install' else 'Uninstalling'} context menu entry...\n")

    if action == "install":
        if not os.path.isfile(CONVERTER_SCRIPT):
            print(f"ERROR: Script not found at:\n  {CONVERTER_SCRIPT}")
            sys.exit(1)
        install()
    else:
        uninstall()

    input("\nPress Enter to close...")

if __name__ == "__main__":
    main()
