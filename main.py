import time
import datetime

print("🚀 تم تشغيل السيرفر بنجاح!")
counter = 1
while True:
    now = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{now}] البوت يعمل في الخلفية - نبضة رقم #{counter}")
    counter += 1
    time.sleep(3)
