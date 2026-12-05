@echo off
title Open Windows Firewall Port 8765 for HRM
echo Adding Windows Firewall rule for HRM Local Server (TCP Port 8765)...
netsh advfirewall firewall add rule name="HRM Local Server (Port 8765)" dir=in action=allow protocol=TCP localport=8765
echo.
echo Done! Other office PCs can now access http://SERVER-IP:8765/index.html
pause
