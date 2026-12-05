============================================================
  HR MANAGEMENT TOOL — OFFICE SERVER PC SETUP GUIDE
============================================================

1. COPY THIS FOLDER
   Copy the entire "1_Server_PC" folder to the Office Server PC
   (for example: C:\HRM\1_Server_PC\).

2. OPEN FIREWALL (ONE-TIME)
   Right-click "OPEN_FIREWALL_PORT_8765.bat" -> Run as Administrator.
   This allows other office PCs and phones to connect to port 8765.

3. RUN THE SERVER
   Double-click "HR_Management.exe".
   - Keep this black console window open (you can minimize it).
   - It automatically creates "hrm_local.db" in this same folder.
   - It will print two URLs:
       This PC   : http://localhost:8765/index.html
       Other PCs : http://<SERVER-IP>:8765/index.html

4. CONNECT ZKTECO DEVICE
   - Make sure the Server PC and ZKTeco device are on the same LAN.
   - Open Settings -> ZKTeco device in the browser.
   - Enter the ZKTeco IP (e.g. 192.168.0.201) and Port (4370) -> Save.
   - The server automatically syncs punches every 2 minutes.

5. OPTIONAL: SET STATIC IP ON SERVER PC
   So the Server IP never changes after a router/PC restart:
   - Set a DHCP Reservation in your Cisco/office router for this PC, OR
   - Set a Static IPv4 address in Windows Network Settings (ncpa.cpl).
