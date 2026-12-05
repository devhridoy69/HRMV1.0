============================================================
  HR MANAGEMENT TOOL — OFFICE PC & CISCO ROUTER ACCESS GUIDE
============================================================

1. HOW TO OPEN HRM FROM ANY OFFICE PC OR PHONE
   - Make sure the Office Server PC is running "HR_Management.exe".
   - Open Chrome / Edge / Safari on any office PC or phone.
   - Type the Server PC's URL shown in the server window, for example:
       http://192.168.0.100:8765/index.html
   - Tip: Bookmark it or create a Desktop Shortcut to that URL.

2. CISCO ROUTER / OFFICE NETWORK CHECKLIST
   If another PC or phone cannot reach http://<SERVER-IP>:8765:

   A) Same Subnet / VLAN:
      - Check that both the Server PC and Client PC are on the same
        VLAN / subnet (e.g. both 192.168.1.x or 10.34.72.x).
      - If your Cisco router separates Wi-Fi and LAN into different
        VLANs, ask your IT/network admin to allow TCP port 8765
        between the Client VLAN and the Server PC IP.

   B) Client Isolation / AP Isolation:
      - On Cisco/office Wi-Fi access points, "Guest" SSIDs often
        block device-to-device traffic (AP Isolation).
      - Connect phones/laptops to the main internal office Wi-Fi.

   C) Windows Firewall on Server PC:
      - Run "OPEN_FIREWALL_PORT_8765.bat" as Administrator on the
        Server PC (located inside the 1_Server_PC folder).

   D) Remote Access Outside Office (Optional):
      - If you ever need access from outside the office, set up
        Port Forwarding on the Cisco router:
          External Port 8765 -> Internal Server PC IP : 8765 (TCP)
        or use a VPN into the office network.
