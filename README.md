# 🔥 ME7.5 Pops & Bangs — Rear Window Activation

### Bosch ME7.5 Pops & Bangs Runtime Map Switcher — By Czarny

> 🔥 Switchable Pops & Bangs for Bosch ME7.5  
> 🪟 Rear Window Heater Activation  
> 🗺️ Dynamic Map Detection  
> 🔄 Runtime Map Switching  
> 🧠 Original Maps Preserved  
> 📊 Automatic XDF Export  
> 🐍 Python + 🪟 Windows EXE  

---


# 📖 About

**ME7.5 Pops & Bangs Rear Window Activation** is an experimental tuning tool for Bosch ME7.5 ECUs.

The program creates a separate **Pops & Bangs map bank** while preserving the original calibration maps.

The Pops & Bangs calibration can then be dynamically selected at runtime using the **rear window heater state**.

```text
Rear Window Heater OFF
        │
        ▼
 ORIGINAL MAP BANK
        │
        ├── KFZWMN
        ├── KFNWEGM
        ├── KFTVSA
        └── KFTVSAKAT


Rear Window Heater ON
        │
        ▼
 POPS & BANGS BANK
        │
        ├── KFZWMN_PB
        ├── KFNWEGM_PB
        ├── KFTVSA_PB
        └── KFTVSAKAT_PB
```

The original calibration maps remain untouched.

---

# ⚙️ Features

- 🔍 Automatic ECU identification
- 🗺️ Automatic map detection
- 🔥 Separate Pops & Bangs calibration bank
- 🪟 Rear Window Heater activation
- 🔄 Runtime map switching
- 🧠 Original maps preserved
- 📍 Automatic free-space detection
- 🧩 Runtime code cave allocation
- 🛠️ Automatic lookup hook installation
- 📊 XDF generation
- 📝 Detailed build log
- 🔧 ME7 checksum support
- 🐍 Python version
- 🪟 Standalone Windows EXE

---

# 🗺️ Maps

The runtime selector currently handles:

| Map | Function |
|---|---|
| **KFZWMN** | Minimum ignition angle |
| **KFNWEGM** | RPM / overrun related control |
| **KFTVSA** | Overrun timing |
| **KFTVSAKAT** | Catalyst-related overrun timing |

Each map is copied into a separate P&B bank before modification.

---

# 🔥 Pops & Bangs Profiles

Three profiles are available:

```text
[1] LOW
[2] MEDIUM
[3] HIGH
```

This allows the desired Pops & Bangs calibration to be selected during patching.

---

# 🪟 Rear Window Activation

The runtime selector uses the rear window heater state.

```text
Rear Window OFF
      │
      └──► STOCK / ORIGINAL

Rear Window ON
      │
      └──► POPS & BANGS
```

This allows Pops & Bangs to be enabled or disabled without reflashing the ECU.

---

# 🧠 Runtime Switching

The patch redirects selected ME7.5 map lookup routines through small runtime wrappers.

The wrappers determine which calibration bank should be used.

```text
            ECU MAP REQUEST
                   │
                   ▼
          Runtime Selector
                   │
          ┌────────┴────────┐
          │                 │
    Heater OFF         Heater ON
          │                 │
          ▼                 ▼
      ORI MAP            P&B MAP
```

---

# 🛡️ Original Maps

The tool does **not** directly overwrite the original calibration maps when using runtime switching.

Instead:

```text
ORIGINAL MAP
     │
     ├── preserved
     │
     └── copied
            │
            ▼
       P&B MAP BANK
            │
            ▼
       profile patch
```

This makes it possible to switch between stock and Pops & Bangs behavior at runtime.

---

# 💻 Usage — Windows

Place your BIN next to the executable.

Example:

```cmd
Pops_rearwindow.exe K04.bin
```

Then select:

```text
Select Pops & Bangs profile:

[1] LOW
[2] MEDIUM
[3] HIGH
```

and the activation method.

The program generates a patched BIN together with supporting files.

---

# 🐍 Usage — Python

Python 3 is required.

```bash
python Pops_rearwindow_FIXED.py K04.bin
```

---

# 📦 Output

Example:

```text
K04_POPS_MEDIUM_REAR.bin
K04_POPS_MEDIUM_REAR.xdf
K04_POPS_MEDIUM_REAR.log
```

The log contains information about:

- detected ECU
- detected maps
- original map addresses
- P&B map addresses
- allocated code cave
- installed hooks
- runtime routing
- checksum status

---

# ⚠️ Checksum

After modifying an ECU binary, the checksum must be valid before flashing.

If the checksum utility is unavailable, the program will report:

```text
CHECKSUM REQUIRED
```

Always verify the final binary before flashing it to an ECU.

---

# ⚠️ Disclaimer

This project is intended for **research, education and experimental ECU calibration development**.

Modifying ECU firmware can cause engine damage, ECU failure, catalyst damage or other unintended behavior if used incorrectly.

Use at your own risk.

Always keep an original ECU backup before flashing modified firmware.

---

# 🚗 Platform

Designed for:

- Bosch ME7.5
- VAG 1.8T
- 1 MB ECU binaries

Compatibility with every ME7.5 software version is **not guaranteed**.

---


🚗 Supported ECUs
The current version has been tested on the following Bosch ME7.5 1MB software variants:

1.8T 20V 150HP
1.8T 20V 180HP
1.8T 20V 210HP
1.8T 20V 225HP
Support for additional ME7.5 variants is continuously being expanded.





# 👨‍💻 Author

**LDRNX**

Bosch ME7.5 reverse engineering, calibration tools and experimental runtime patches.

---

# 📜 License

Open Source.

See the repository license for details.

---

Software License

Copyright © 2026 LDRXN

This software is free and open-source software distributed under the terms of the GNU General Public License, version 3 (GNU GPL v3).

Every user is permitted to:

- use the software free of charge for private and commercial purposes;
- copy and redistribute the original software;
- access the source code;
- study and modify the source code;
- create modified versions of the software;
- distribute modified versions of the software.

When publicly distributing a modified version of the software, the applicable copyright and license notices must be preserved and the corresponding source code must be made available under the terms of the GNU GPL v3.

The software is provided “AS IS”, without warranty, to the extent permitted by applicable law. LDRXN provides no warranty regarding the software's fitness for a particular purpose or error-free operation.

This notice is a summary of the licensing terms. The complete GNU General Public License version 3 supplied with the software constitutes the applicable license terms.

---

# ⭐ Support

If you find the project useful, consider giving the repository a ⭐.

Testing, feedback and reports from different ME7.5 software versions are welcome.


<h2 align="center">❤️ Want to say thank you?</h2>

<p align="center">
If this project helped you and you would like to show your appreciation,<br>
<strong>there is no need to support me financially.</strong>
</p>

<p align="center">
Instead, if you are willing and able, please consider supporting organizations<br>
that help children and people fighting serious illnesses.
</p>

<table align="center">
<tr>
<td align="center">

<a href="https://www.siepomaga.pl/">
<img src="https://img.shields.io/badge/SUPPORT-SIEPOMAGA.PL-ff4f81?style=for-the-badge" alt="Support Siepomaga.pl">
</a>

</td>
<td align="center">

<a href="https://cancerfighters.pl/">
<img src="https://img.shields.io/badge/SUPPORT-CANCER%20FIGHTERS-e30613?style=for-the-badge" alt="Support Cancer Fighters">
</a>

</td>
</tr>
</table>

<p align="center">
<strong>Thank you for using my project. ❤️</strong><br><br>
If it helped you, consider helping someone who truly needs it.<br>
Even a small contribution can make a meaningful difference.
</p>

---
