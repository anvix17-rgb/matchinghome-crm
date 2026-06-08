Set sh = CreateObject("WScript.Shell")
sh.Run "taskkill /F /IM python.exe", 0, True
sh.Run "taskkill /F /IM py.exe", 0, True
sh.Run "taskkill /F /IM cmd.exe", 0, True
sh.Run "taskkill /F /IM WindowsTerminal.exe", 0, True
sh.Run "taskkill /F /IM OpenConsole.exe", 0, True
