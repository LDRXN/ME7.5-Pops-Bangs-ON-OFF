# 🔥 ME7.5 Pops & Bangs ON/OFF

### Bosch ME7.5 Pops & Bangs Runtime Map Switcher — By LDRXN

> 🔥 Switchable Pops & Bangs for Bosch ME7.5
> 🔘 Four selectable activation methods
> 🎚️ Three intensity profiles
> 🗺️ Dynamic Map Detection
> 🔄 Runtime Map Switching
> 🧠 Original Maps Preserved in switched modes
> 📊 Automatic XDF Export
> 🐧 Linux & 🪟 Windows

---

# 📖 About

**ME7.5 Pops & Bangs ON/OFF** is an open-source experimental tuning tool for Bosch ME7.5 ECUs.

The program creates a separate **Pops & Bangs map bank** while preserving the original calibration maps when a switched activation method is selected.

The Pops & Bangs calibration can be dynamically enabled or disabled at runtime using original ECU input signals.

Four activation methods are available:

- 🔥 Always Active
- 🪟 Rear Window Heater
- 🚗 Cruise Control Main Switch
- ❄️ A/C Compressor Enable Condition

The original input BIN file is **never overwritten**.

---

# ⚙️ Features

- 🔍 Automatic ECU identification from `.ecu`
- 🗺️ Automatic map detection
- 📐 Automatic map axis detection
- 🔥 Separate Pops & Bangs calibration bank
- 🎚️ LOW / MEDIUM / HIGH profiles
- 🔘 Four selectable activation methods
- 🔄 Runtime map switching
- 🧠 Original maps preserved in switched modes
- 📍 Automatic free-space detection
- 📦 Split map bank allocation
- 🧩 Runtime code cave allocation
- 🛠️ Automatic lookup hook installation
- 🔍 Dynamic RAM address and bit mask detection
- 📊 Automatic TunerPro XDF generation
- 📝 Detailed build log
- 🔧 Automatic ME7Sum checksum correction
- 🎨 Colored terminal interface
- 🐧 Linux support
- 🪟 Windows support
- 🛡️ Original BIN file never overwritten

---

# 🗺️ Maps

The runtime selector currently handles four calibration maps:

| Map           | Function                                | Dimensions |
| ------------- | --------------------------------------- | ---------- |
| **KFZWMN**    | Minimum ignition angle                  | 12 × 16    |
| **KFNWEGM**   | Overrun fuel cut engagement RPM         | 8 × 5      |
| **KFTVSA**    | Overrun fuel cut delay                  | 8 × 5      |
| **KFTVSAKAT** | Catalyst-related overrun fuel cut delay | 4 × 8      |

In switched activation modes, each map is copied into a separate P&B bank before modification.

The original X/Y axes are shared between the original maps and the Pops & Bangs maps.

---

# 🔥 Pops & Bangs Profiles

Three profiles are available:

```text
Select Pops & Bangs profile:

  [1] LOW
  [2] MEDIUM
  [3] HIGH

Choice:
```

| Profile | Description                        |
| ------- | ---------------------------------- |
| LOW     | Lower intensity calibration        |
| MEDIUM  | Intermediate intensity calibration |
| HIGH    | More aggressive calibration        |

This allows the desired Pops & Bangs intensity to be selected during patching.

The actual sound and intensity depend on the engine, exhaust system and vehicle configuration.

---

# 🔘 Activation Methods

```text
Select activation method:

  [1] Always Active
  [2] Rear Window Heater (CAN Clima1 ONLY)
  [3] Cruise Main Switch ON/OFF
  [4] A/C - B_koe (compressor enable condition)

Choice:
```

## 🔥 1. Always Active

In this mode, the Pops & Bangs profile is permanently applied to the calibration maps.

```text
ALWAYS ACTIVE
      │
      └──► POPS & BANGS
```

No additional switch or runtime selector is required.

The selected profile is applied directly to the calibration maps in the generated BIN.

The original input BIN remains unchanged.

**Activation argument:** `always`

---

## 🪟 2. Rear Window Heater

The runtime selector uses the original rear window heater status received by the ECU via the **Clima1 CAN message**.

**ECU variable: `B_sksc`**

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

This allows Pops & Bangs to be enabled or disabled without reflashing the ECU.

### ⚠️ Compatibility Notice

This activation method requires the rear window heater status to be transmitted to the engine ECU via CAN.

**Golf Mk4 and similar vehicles without the rear window heater CAN signal cannot use this activation method.**

Having a physical rear window heater button does not guarantee compatibility.

The `B_sksc` variable should be verified using live ECU logging.

**Activation argument:** `rear`

---

## 🚗 3. Cruise Control Main Switch

The runtime selector uses the original cruise control main ON/OFF switch.

**ECU variable: `S_fgrhs`**

```text
Cruise Main Switch OFF
        │
        └──► ORIGINAL MAP BANK

Cruise Main Switch ON
        │
        └──► POPS & BANGS BANK
```

The activation is controlled by the **main cruise control switch**, not the SET or RES buttons.

Cruise control does not need to be actively maintaining vehicle speed.

The required signal must be available in the matching ECU definition.

**Activation argument:** `cruise`

---

## ❄️ 4. A/C Compressor Enable Condition

The runtime selector uses the original ECU air conditioning compressor-enable condition.

**ECU variable: `B_koe`**

```text
B_koe = 0
    │
    └──► ORIGINAL MAP BANK

B_koe = 1
    │
    └──► POPS & BANGS BANK
```

### ⚠️ Important

The `B_koe` variable represents the ECU compressor-enable condition, not the physical A/C button state.

The ECU may change this condition depending on operating conditions, even when the A/C button remains switched on.

Actual signal behavior must be verified using live ECU logging before relying on this activation method.

**Activation argument:** `ac`

---

# 📋 Activation Overview

| Activation            | ECU Variable | OFF      | ON           |
| --------------------- | ------------ | -------- | ------------ |
| Always Active         | Not required | —        | Pops & Bangs |
| Rear Window Heater    | B_sksc       | Original | Pops & Bangs |
| Cruise Main Switch    | S_fgrhs      | Original | Pops & Bangs |
| A/C Compressor Enable | B_koe        | Original | Pops & Bangs |

All switched activation methods are **level-sensitive**.

The current state of the selected ECU signal determines which map bank is active.

There is no toggle counter, button-press sequence or additional stored activation state.

---

# 🧠 Runtime Switching

The patch redirects selected ME7.5 map lookup routines through small runtime wrappers.

The wrappers determine which calibration bank should be used based on the selected activation input.

```text
               ECU MAP REQUEST
                      │
                      ▼
              Runtime Selector
                      │
              Activation Input
                      │
           ┌──────────┴──────────┐
           │                     │
      Input OFF              Input ON
           │                     │
           ▼                     ▼
    ORIGINAL MAP BANK      P&B MAP BANK
```

The original Bosch map access routines are preserved and reused by the runtime selectors.

Activation addresses and bit masks are dynamically extracted from the matching `.ecu` definition.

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

This makes it possible to switch between the original calibration and Pops & Bangs behavior at runtime.

In Always Active mode, the selected profile is applied directly to the original map locations in the generated BIN.

The source BIN file is never modified.

---

# 📦 Split Map Bank Allocation

The current version supports split calibration bank allocation.

If sufficient contiguous FLASH space cannot be located, the program attempts to allocate the required map copies individually within supported DPP memory pages.

This improves compatibility with firmware where a single large free memory region is unavailable.

If suitable memory regions or supported lookup routines cannot be identified, the patcher aborts.

---

# 📄 ECU Definition — ME7Info

A matching `.ecu` file is required for switched activation methods.

The `.ecu` definition can be generated using ME7Info.

The program automatically searches for a matching definition next to the input BIN.

```text
K04.bin
K04.ecu
```

Alternatively, the ECU definition can be specified manually:

```bash
python Pops_ON_OFF.py K04.bin --ecu K04.ecu
```

The following information is extracted from the ECU definition:

- ECU hardware number
- ECU software number
- VAG part number
- Software version
- Activation variable address
- Data size
- Activation bit mask

The patcher validates the ECU identity and activation input definition before installing the runtime selector.

Always use an ECU definition matching your original firmware.

---

# 💻 Usage — Windows

Python 3.10 or newer is required.

Place your BIN and matching ECU definition next to the Python script.

```cmd
python Pops_ON_OFF.py K04.bin
```

Select the Pops & Bangs profile:

```text
[1] LOW
[2] MEDIUM
[3] HIGH
```

Then select the activation method:

```text
[1] Always Active
[2] Rear Window Heater
[3] Cruise Main Switch
[4] A/C Compressor Enable
```

The program generates a patched BIN together with supporting files.

---

# 🐧 Usage — Linux

```bash
python3 Pops_ON_OFF.py K04.bin
```

Wine is required only for automatic checksum correction using `me7sum.exe`.

---

# 🛠️ Command-Line Arguments

The program supports direct profile and activation configuration.

| Argument              | Available options               |
| --------------------- | ------------------------------- |
| `--ecu`               | Path to matching ECU definition |
| `-p` / `--profile`    | low, medium, high               |
| `-a` / `--activation` | always, rear, cruise, ac        |
| `--help`              | Display available arguments     |

## Always Active

```bash
python Pops_ON_OFF.py K04.bin -p low -a always
```

## Rear Window Heater

```bash
python Pops_ON_OFF.py K04.bin --ecu K04.ecu -p medium -a rear
```

## Cruise Control Main Switch

```bash
python Pops_ON_OFF.py K04.bin --ecu K04.ecu -p medium -a cruise
```

## A/C Compressor Enable

```bash
python Pops_ON_OFF.py K04.bin --ecu K04.ecu -p low -a ac
```

Linux users can replace `python` with `python3`.

---

# 📦 Output

Example output for the MEDIUM profile with Cruise Control activation:

```text
K04_POPS_MEDIUM_CRUISE.bin
K04_POPS_MEDIUM_CRUISE.xdf
```

After successful checksum correction:

```text
K04_POPS_MEDIUM_CRUISE_CSOK.bin
K04_POPS_MEDIUM_CRUISE_CSOK.xdf
K04_POPS_MEDIUM_CRUISE_CSOK.log
```

The log contains information about:

- Input and output files
- Selected Pops & Bangs profile
- Selected activation method
- Original map addresses
- P&B map addresses
- Activation RAM address
- Activation bit mask
- Allocated code cave
- Installed hooks
- Runtime selector
- Modified calibration bytes
- Checksum status
- Generated XDF definition

---

# 📊 Automatic TunerPro XDF Export

The program automatically generates a TunerPro XDF definition.

In switched activation modes, the generated XDF contains eight calibration tables.

### Original Map Bank

```text
KFZWMN
KFNWEGM
KFTVSA
KFTVSAKAT
```

### Pops & Bangs Map Bank

```text
P&B_KFZWMN
P&B_KFNWEGM
P&B_KFTVSA
P&B_KFTVSAKAT
```

The generated definition includes map addresses, dimensions, axes, units and conversion factors.

Both banks can be edited independently in TunerPro, although the original X/Y axes are shared.

In Always Active mode, four calibration tables are exported.

---

# 🖥️ Example

```text
╔══════════════════════════════════════════════════════════════════════╗
║          ME7.5 1.8T  •  POPS & BANGS  •  SWITCH ACTIVATION            ║
╚══════════════════════════════════════════════════════════════════════╝

[ OK ] BIN loaded: K04.bin
[ OK ] BIN size: 1048576 bytes (1 MB)

──────────────────────── CONFIGURATION ────────────────────────────────

[ OK ] Profile selected: MEDIUM
[ OK ] Activation selected: CRUISE MAIN SWITCH

──────────────────────── MAP DETECTION ────────────────────────────────

[ OK ] KFZWMN found
[ OK ] KFNWEGM found
[ OK ] KFTVSA found
[ OK ] KFTVSAKAT found

[ OK ] All 4 required maps found.

──────────────────────── FREE SPACE SEARCH ────────────────────────────

[ OK ] Searching for safe free flash area...

──────────────────────── MAP BANK CREATION ────────────────────────────

[ OK ] Copying KFZWMN
[ OK ] Copying KFNWEGM
[ OK ] Copying KFTVSA
[ OK ] Copying KFTVSAKAT

[ OK ] P&B map bank successfully created.
[ OK ] Original maps preserved.

──────────────────────── RUNTIME SELECTOR ──────────────────────────────

[ OK ] Runtime code cave allocated
[ OK ] Runtime selector installed.

──────────────────────── CHECKSUM ──────────────────────────────────────

[ OK ] Running checksum correction...
[ OK ] Checksums corrected.

──────────────────────── OUTPUT ────────────────────────────────────────

Profile         : MEDIUM
Activation      : CRUISE MAIN SWITCH
ORI bank        : PRESERVED
P&B bank        : CREATED
Runtime switch  : INSTALLED
Dashboard       : NONE
Checksum        : OK

BUILD SUCCESSFUL
```

Illustrative console output. Actual results depend on firmware compatibility and successful checksum correction.

---

# ⚙️ Requirements

### General

- Python 3.10 or newer
- Bosch ME7.5 ECU firmware
- 1 MB BIN file
- Matching `.ecu` definition for switched activation
- `me7sum.exe` for automatic checksum correction

### Windows

- Python 3
- Windows Terminal recommended

### Linux

- Python 3
- Wine for automatic checksum correction

No additional Python packages are required.

---

# ⚠️ Checksum

After modifying an ECU binary, the checksum must be valid before flashing.

The program automatically searches for `me7sum.exe` in the script directory, current working directory or input BIN directory.

If checksum correction is unavailable or fails, the program will report:

```text
BUILD COMPLETE - CHECKSUM REQUIRED
```

**Never flash a modified BIN file with an invalid checksum.**

Always independently verify the final binary using ME7Check or another appropriate checksum verification tool.

A successful checksum correction does not guarantee that the injected ASM code is compatible with every ECU software version.

---

# 🚗 Platform

Designed for:

- Bosch ME7.5
- VAG 1.8T 20V
- 1 MB ECU binaries

Compatibility with every ME7.5 software version is **not guaranteed**.

---

# 🚗 Supported ECUs

The intended engine variants are:

| Engine   |  Power | ECU         |
| -------- | -----: | ----------- |
| 1.8T 20V | 150 HP | Bosch ME7.5 |
| 1.8T 20V | 180 HP | Bosch ME7.5 |
| 1.8T 20V | 210 HP | Bosch ME7.5 |
| 1.8T 20V | 225 HP | Bosch ME7.5 |

The software is primarily intended for these four engine families.

Compatibility depends on the individual ECU software version, calibration layout, available FLASH memory and supported Bosch lookup routines.

Support for additional ME7.5 variants is continuously being expanded.

---

# 🧪 Development Status

**Current version: V1.9 — Split Bank**

The current implementation has undergone programmatic regression testing using Bosch ME7.5 firmware:

```text
06A906032DR
Software Version: 0002
```

The project remains experimental.

Physical ECU operation, CAN activation signals and scheduler timing require further validation.

Testing and feedback from different Bosch ME7.5 software versions are highly appreciated.

---

# ⚠️ Disclaimer

This project is intended for **research, education and experimental ECU calibration development**.

Modifying ECU firmware can cause engine damage, ECU failure, catalyst damage, turbocharger damage or other unintended behavior if used incorrectly.

Pops & Bangs may significantly increase exhaust temperatures and thermal stress, particularly when using more aggressive calibration profiles.

The software is provided **"AS IS"**, without warranty of any kind.

To the extent permitted by applicable law, the author assumes no responsibility for damage resulting from the use or misuse of this software.

Always keep an original ECU backup and ensure that an appropriate recovery method is available.

Verify the modified firmware and activation inputs before programming the ECU.

Use only where permitted by applicable noise, emissions and vehicle regulations.

**Use this software entirely at your own risk.**

---

# 🤝 Contributing

Bug reports, feature requests and Pull Requests are always welcome.

When reporting an issue, please provide:

- ECU hardware number
- ECU software number
- VAG part number
- Selected Pops & Bangs profile
- Selected activation method
- Complete console output
- Original BIN and matching ECU definition, if authorized to share

Please compress attached files using **ZIP**, not RAR.

Every contribution helps improve compatibility with additional ME7.5 software versions.

---

# 🌍 Open Source

This project is **Open Source**.

Everyone is welcome to:

- ⭐ Star the repository
- 🐞 Report bugs
- 💡 Suggest new features
- 🔧 Submit Pull Requests
- 🧪 Test different ECU software versions
- ❤️ Help improve the project

Third-party tools remain subject to their respective licensing and distribution terms.

---

# 👨‍💻 Author

**LDRXN**

Bosch ME7.5 reverse engineering, calibration tools and experimental runtime patches.

---

# ⭐ Support

If you find the project useful, consider giving the repository a ⭐.

Testing, feedback and reports from different ME7.5 software versions are welcome.

Thank you for your support and happy tuning! 🚗💨

---

\<h2 align="center">❤️ Want to say thank you?\</h2>

\<p align="center"> If this project helped you and you would like to show your appreciation,\<br> \<strong>there is no need to support me financially.\</strong> \</p>

\<p align="center">
Instead, if you are willing and able, please consider supporting organizations\<br>
that help children and people fighting serious illnesses.
\</p>

\<table align="center">
\<tr>
\<td align="center">

\<a href="[https://www.siepomaga.pl/](https://www.siepomaga.pl/)">
\<img src="[https://img.shields.io/badge/SUPPORT-SIEPOMAGA.PL-ff4f81?style=for-the-badge](https://img.shields.io/badge/SUPPORT-SIEPOMAGA.PL-ff4f81?style=for-the-badge)" alt="Support Siepomaga.pl">
\</a>

\</td>
\<td align="center">

\<a href="[https://cancerfighters.pl/](https://cancerfighters.pl/)">
\<img src="[https://img.shields.io/badge/SUPPORT-CANCER%20FIGHTERS-e30613?style=for-the-badge](https://img.shields.io/badge/SUPPORT-CANCER%20FIGHTERS-e30613?style=for-the-badge)" alt="Support Cancer Fighters">
\</a>

\</td>
\</tr>
\</table>

\<p align="center">
\<strong>Thank you for using my project. ❤️\</strong>\<br>\<br>
If it helped you, consider helping someone who truly needs it.\<br>
Even a small contribution can make a meaningful difference.
\</p>

---

