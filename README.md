# College Portal

A web app with separate student, faculty and admin access, dashboards, student and
faculty records, attendance, marks, notifications with email, class timetables, and CSV and Excel import.

## Start it on Windows

1. Unzip the folder somewhere permanent, such as Documents. Avoid
   folders nested many levels deep: Windows skips files when the full path is too long.
2. Install Python 3.10 or newer from https://www.python.org/downloads/ if you don't have it.
3. Double-click `start.bat`. The first start downloads what it needs, so it needs internet.
4. Open http://localhost:5000 in your browser.
5. Create the admin account when asked. Nobody can sign in until this is done.

Close the black window, or press Ctrl+C in it, to stop the portal.

On Mac or Linux:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
```

## Install it as an app on Windows

Install Python as in step 2 above, then double-click `install_app.bat`. It puts a **College Portal** icon on the
desktop, which opens the portal in its own window without a terminal. Closing the window stops the portal, so
waiting emails go out the next time it is open. Keep the folder where it is, because the app runs from it.

Each computer that installs the app has its own separate records. To share one set of records between people,
run the portal on one computer or put it online.

## Run it as an Android app

The `android-app` folder is an Android Studio project that shows the portal as a phone app.

1. Install Android Studio from https://developer.android.com/studio with the **Standard** setup.
2. Choose **Open** and select the `android-app` folder. Wait for the sync at the bottom to finish.
3. In **Device Manager**, add a phone with a Google Play or Google APIs image and start it.
4. Start the portal on this computer. It must be at http://localhost:5000.
5. Press the green **Run** button.

`http://10.0.2.2:5000` is how the emulator reaches this computer.

### On a real Android phone, over Wi-Fi

1. On the computer, set the Wi-Fi to a **Private network** (Settings > Network & internet > Wi-Fi > your network).
2. Open **College Portal for phones** on the desktop (`install_app.bat` makes it). It shows an address such as
   `192.168.1.5:5000`. The first time, allow Windows Firewall for **Private networks** only.
3. In Android Studio choose **Build > Generate App Bundles or APKs > Generate APKs**, then **locate**. Copy
   `app-debug.apk` to the phone and open it there to install.
4. Open College Portal on the phone and type the address. The phone must be on the same Wi-Fi or hotspot.

Use this only on your own Wi-Fi or hotspot: on a shared network other people could reach the sign-in page, and
plain http is not encrypted. The address can change when the Wi-Fi reconnects; the app then asks for it again.
To use it from anywhere, put the portal online with https and type its `https://` address in the app.

The list of temporary faculty passwords can't be saved as a file from the Android app. Use a computer for that.

## See the dashboard inside VS Code

Run `start.bat` once first. Then open this folder in VS Code and press **F5**. The website starts and its
dashboard opens in a tab. This uses the browser built into recent versions of VS Code, so no extension is needed.

## Try it with sample data

The `sample_data` folder has made-up records. Sign in as admin, then:

1. Faculty > Import file > `faculty.xlsx`. Save the temporary passwords it shows.
2. Students > Import file > `students.xlsx`.
3. Timetable > choose CSE, 1st year, section A > Import file > `timetable-grid.xlsx`.
4. Marks > Import file > `marks.xlsx`.

## Who can do what

| | Student | Faculty | Admin |
|---|---|---|---|
| Sign up by themselves | Yes | No, the admin adds them | No |
| Student records | Own only | View, add, edit, import, download | Same, plus delete |
| Own contact details | Edit | Edit | |
| Faculty profiles | View, without phone or ID | View all, edit own | Add, edit, import, delete |
| Timetable | View and download own class | View, change, import and download any class | Same as faculty |
| Marks | View own | Enter, change, import and download any class | Same as faculty |
| Attendance | View own | Take, change and download any class | Same as faculty |
| Notifications | Receive | Receive, send to a class or selected students | Send to anyone, see all sent |
| Reset passwords, departments, exams, period timings | No | No | Yes |

## How accounts work

- **Students** sign up with their details, then sign in with their register number. If the college
  has already added or imported the student, the email and date of birth they enter must match that
  record. If either is missing from the record, staff can fill it in, or the admin can open the
  student and choose "Create sign-in".
- A new register number that is not in the records can also sign up. The portal can't tell whether
  that person is really a student, so look through new sign-ups from time to time.
- **Faculty** get a temporary password from the admin and choose their own at first sign-in.
- **Forgotten password:** the admin opens the person's page and chooses "Reset password".

## Marks

1. Open **Marks > Enter marks**, then choose the class, semester, exam and subject.
2. Set the maximum marks and type each student's mark, or AB for absent.
3. Save. Students see their marks at once on their dashboard and under **My marks**.

**Marks** shows each class's totals, percentages and pass or fail, and downloads them to Excel or CSV.
Exam names and the pass mark are under **Settings > Exams and marks**.

My marks and each student's page also add the marks up across all exams, by subject and semester.

## Attendance

1. Open **Attendance**, choose the class and date, then choose **Take attendance** for a period. Faculty can
   also start from today's classes on their dashboard.
2. Everyone starts as present. Mark who is absent, check the subject and save.

Percentages are worked out at once for each subject and overall. A student who drops below the minimum gets
one alert. If they recover and drop again, they get another. Staff can also send alerts by hand from the
Attendance page. The minimum (75%), the number of classes before alerts (10) and the first day to count from
are under **Settings > Attendance**. Change the first day at the start of each semester.

## Notifications and email

**Send email** on the dashboard lists everyone with their email address: tick people, write the message and send.
It can also write to a class, selected students, all students, faculty or everyone.
Messages appear in the portal, and by email once the admin sets it up:

1. Use an email account for the college. For Gmail, turn on 2-Step Verification and create an app password.
2. Fill in **Settings > Notifications and email**, tick "Send notifications by email" and save.
3. Send yourself a test email.

Each person gets a separate email, so addresses are not shared. If sending fails, the portal keeps trying and
shows the reason. Emails only go out while the portal is running. Free email accounts limit how many
messages they send in a day, so a large college needs a bulk email service.

The email password is stored in the database in the `data` folder, so keep that folder private.

## Importing files

`.csv` and `.xlsx` files work. Each import page has a template and lists the headings it reads.
Rows with problems are listed with the reason, and all other rows are saved.

## Put it online

To use the portal and the phone app from anywhere, without this computer, host it online. These steps use
PythonAnywhere's free plan, which gives an address like `https://yourname.pythonanywhere.com`.

1. Sign up at https://www.pythonanywhere.com (Beginner account).
2. On the **Files** tab, upload the project as a zip (the code, plus `data/` if you want to keep your records),
   then in a **Bash** console run `unzip -o portal-online.zip` (and `unzip -o portal-data.zip`).
3. In the console: `pip3.13 install --user -r college-portal/requirements.txt` (use the Python version you pick in step 4).
4. On the **Web** tab: **Add a new web app > Manual configuration** and pick the newest Python. Open the
   **WSGI configuration file** and replace everything in it with:

       import sys; sys.path.insert(0, "/home/USERNAME/college-portal")
       from hosted import application

   Add a static files entry: URL `/static/`, directory `/home/USERNAME/college-portal/portal/static`.
   Turn on **Force HTTPS**, then **Reload**.
5. Sign in as admin and set **Settings > Notifications and email > Portal address** to the https address.

Notes: free web apps stop after a month unless you sign in and choose **Run until 1 month from today** on the Web
tab (nothing is deleted). Free accounts can only send email through Gmail. The first admin can't be created
online, so upload `data/` from a computer where the portal is already set up. Online, email goes out right after
the page that queued it, because the host doesn't allow background threads (`hosted.py`).

## Letting other computers use it

By default, only the computer running the portal can open it. To open it to your local network, run
this in PowerShell in the portal folder after the first start:

```
$env:HOST = "0.0.0.0"; .venv\Scripts\python.exe run.py
```

Others can then open `http://<this computer's IP address>:5000`. This connection is not encrypted, so
use it only on a network you trust. Before putting the portal on the internet, host it behind HTTPS
(for example with Caddy or nginx) and set the environment variable `HTTPS=1`.

## Your data

Everything is stored in the `data` folder: the database, faculty photos and the sign-in key. Back up
that folder regularly with the portal stopped, and keep it private.

## Code layout

- `run.py` starts the server, `windows_app.py` opens it as an app
- `portal/auth.py` sign in, sign up, setup and passwords
- `portal/security.py` role checks and form protection
- `portal/students.py`, `faculty.py`, `attendance.py`, `marks.py`, `notifications.py`, `timetable.py`, `admin.py` one file per area
- `portal/mailer.py` sends email in the background
- `portal/records.py` field names and checking rules
- `portal/sheets.py` CSV and Excel reading and writing
- `portal/db.py` database tables
- `portal/templates`, `portal/static` pages and styling
- `android-app` the Android Studio project
- `tests` automated tests: `pip install pytest`, then `python -m pytest tests`
