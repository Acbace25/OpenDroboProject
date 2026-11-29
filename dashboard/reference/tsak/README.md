Take the `drobo_vitals.py` and run it against your Drobo 5N's IP address

```shell
$ python3 ./drobo_vitals.py 192.168.1.77
==============================================================
  System Information
==============================================================
    Name             Drobo
    Serial Number    DRB125201A00264
    Health           Good
    Firmware         4.3.1-8.126.117497
    Uptime           0 days: 00:20
    Temperature      37 C
    Capacity         6798.8 GB used / 8917.4 GB (2118.5 GB free)
    Model            Drobo 5N
==============================================================
  Drive Information
==============================================================
    Bay 0
      Vendor ID      WDC
      Product ID     WD30EZRX-00M
      Serial Number  WD-WCAWZ1489681
      Firmware       80.00A80
      Health         Healed
      Capacity       3000.6 GB
      Drive Type     HDD
      Error Count    5
    Bay 1
      Vendor ID      WDC
      Product ID     WD30EZRX-00D
      Serial Number  WD-WMC1T2471571
      Firmware       80.00A80
      Health         Good
      Capacity       3000.6 GB
      Drive Type     HDD
      Error Count    1
    Bay 2
      Vendor ID      WDC
      Product ID     WD30EZRX-00D
      Serial Number  WD-WMC1T2491232
      Firmware       80.00A80
      Health         Good
      Capacity       3000.6 GB
      Drive Type     HDD
    Bay 3
      Vendor ID      WDC
      Product ID     WD30EZRX-00D
      Serial Number  WD-WMC1T3160497
      Firmware       80.00A80
      Health         Good
      Capacity       3000.6 GB
      Drive Type     HDD
    Bay 4
      Vendor ID      WDC
      Product ID     WD30EZRX-00D
      Serial Number  WD-WMC1T2490631
      Firmware       80.00A80
      Health         Good
      Capacity       3000.6 GB
      Drive Type     HDD
    Bay 5: (empty)
==============================================================
  Network Information
==============================================================
    IP Address       192.168.1.77
    MAC Address      00:1A:62:03:C3:1E
    Port Speed       1000
    Port Duplex      full
    Subnet Mask      255.255.255.0
    Default Gateway  192.168.1.254
    DNS Server 1     192.168.1.53
    DNS Server 2     8.8.4.4
==============================================================
  Installed Apps
==============================================================
    openssh 6.2.2    running
                     SSH and SFTP server
    mc 4.8.14        running
                     Midnight Commander is a visual file manager in text-mode console
==============================================================
```