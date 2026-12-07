# Smart Healthcare IoT – two separate sites

smart-healthcare-sites/
├── shared/    code used by both sites
│   ├── common.css   theme, cards, tiles, buttons, login styles
│   └── common.js    dummy data, alert rules, chart, sensor simulation, sync, login
├── doctor/    DOCTOR site
│   ├── index.html · style.css · app.js
└── patient/   PATIENT site
    ├── index.html · style.css · app.js

## Run it
Open a terminal in this folder and start a tiny local server:

    python3 -m http.server 8000

Then open, in two browser tabs (or two windows):
- Doctor:  http://localhost:8000/doctor/    (dr.martin@hospital.com / doctor123)
- Patient: http://localhost:8000/patient/   (ewen@patient.com / patient123)

Both tabs must use the same address so they can talk to each other.
Press the SOS button on the patient site: the doctor site shows the alert at once.
If only one site is open, it runs alone with simulated sensors.

Demo only: logins are checked in the browser, so they are NOT secure.
