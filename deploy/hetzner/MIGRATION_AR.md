# نقل رمزون إلى Hetzner — خطة تشغيل مرحلية وآمنة

**الحالة: ملفات تجهيز واختبار؛ ليست نقلًا مكتملًا إلى الإنتاج.** تعمل خدمة العملاء ولوحة الإدارة مبدئيًا على `127.0.0.1` فقط، ولا تُنشر للخارج قبل إعداد النطاق وHTTPS والمصادقة والحماية.

## لماذا لا نستعمل docker-compose.yml الموجود في الجذر؟
الملف القديم يفتح PostgreSQL للعالم عبر `5432:5432`، ولا يشغّل لوحة الإدارة مستقلة، وNginx يعمل دون HTTPS. لهذا أنشأنا ملفًا منفصلًا يحمي البيانات أولًا.

## 1) الدخول والاستعداد (في خادم Hetzner عبر SSH)

```bash
sudo apt update
sudo apt install -y git curl ca-certificates
docker --version
docker compose version
sudo mkdir -p /opt/ramzon
sudo chown "$USER":"$USER" /opt/ramzon
git clone https://github.com/rivalstorexyz-code/Virtual-Numbers-Leasing.git /opt/ramzon
cd /opt/ramzon
```

**استخدم الفرع المعدّ للنقل بعد مراجعته أو دمجه في main**. لا تشغّل الخدمات على مصدر لم تراجعه. عند وجود مستودع خاص، يلزم اعتماد GitHub دون مشاركة رمز وصول في أوامر مرئية.

## 2) إعداد البيئة بسرية

```bash
cd /opt/ramzon
cp deploy/hetzner/.env.example .env
chmod 600 .env
openssl rand -hex 24
nano .env
```

ضع في `POSTGRES_PASSWORD` ناتجًا عشوائيًا مستقلًا، ثم القيمة نفسها داخل `DATABASE_URL`. انقل `SIM5_API_KEY` و`ADMIN_SECRET` و`SECRET_KEY` من إعدادات الإنتاج السابقة **عبر قناة آمنة**؛ لا تضعها في GitHub أو في هذه المحادثة. لا تشغّل نسخةً موازيةً من التطبيق تعمل على نفس مخزن الإنتاج عند الاختبار.

تحقق من إعدادات compose دون طباعة السر أمام الآخرين:
```bash
docker compose --env-file .env -f deploy/hetzner/compose.yml config --quiet
```

## 3) ابدأ PostgreSQL المحلي فقط

```bash
cd /opt/ramzon
docker compose -f deploy/hetzner/compose.yml up -d db
docker compose -f deploy/hetzner/compose.yml ps
```

**لا تشغّل customer أو admin قبل استعادة قاعدة Neon.** تنفيذ التطبيق قبل الاستعادة قد يُنشئ حالة بيانات فارغة تلقائيًا.

## 4) نسخ Neon احتياطيًا ونقل قاعدة البيانات

1. من جهاز آمن لديه أدوات PostgreSQL، خذ `pg_dump` من Neon قبل أي تغيير.
2. **تأكد من توافق نسخة pg_dump مع إصدار خادم Neon** (لا تستخدم pg_dump أقدم من خادم Neon).
3. احفظ النسخة خارج Hetzner، واحمها لأنها تتضمن بيانات عملاء وأكواد. احسب SHA256 لها.
4. لا تنشر DSN أو كلمة المرور في سجل أو رسالة. مثال عام (من جهاز آمن يملك متغير `NEON_DATABASE_URL`):
   ```bash
   pg_dump --format=custom --no-owner --no-acl --file ramzon-neon.dump "$NEON_DATABASE_URL"
   sha256sum ramzon-neon.dump
   ```
5. انقل الملف إلى `/opt/ramzon/ramzon-neon.dump` عبر `scp` (ولا تضفه إلى Git).
6. **استعادة في قاعدة محلية جديدة وفارغة فقط**. لا تستخدم الاستعادة في Neon أو قاعدة تحتوي بيانات مهمة:
   ```bash
   cd /opt/ramzon
   docker cp ramzon-neon.dump "$(docker compose -f deploy/hetzner/compose.yml ps -q db)":/tmp/ramzon-neon.dump
   docker compose -f deploy/hetzner/compose.yml exec -T db sh -c 'pg_restore --no-owner --no-acl --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/ramzon-neon.dump'
   ```
7. طابق المخطط والعدادات بين Neon وHetzner، خصوصًا `store_state` و`vouchers` و`orders` و`owner_wallet` داخل JSONB، والجداول/المحفزات الإضافية. افحص `pg_restore` exit code والفروق، وليس مجرد إقلاع PostgreSQL.
8. **التنبيه الأهم:** `voucher_retention.py` في هذه النسخة يفرض مدة احتفاظ 45 يومًا؛ لا تغيّر سياسة 30 يومًا قبل مراجعة ترحيلها ومحفز قاعدة البيانات وأخذ نسخة معتمدة.

## 5) اختبارات معزولة، بدون تحويل العملاء

بعد استعادة نسخة البيانات، احرص على منع إنشاء طلبات 5SIM حقيقية أثناء الاختبارات؛ يفضّل استخدام مفتاح تجريبي/تعطيل مفاتيح الشراء إن أمكن دون إفساد الإقلاع. تشغيل تطبيقين على نسخ من بيانات الطلبات الحية قد يكرر عمليات الشراء أو تغييرات الحالة.

```bash
docker compose -f deploy/hetzner/compose.yml up -d --build customer admin
docker compose -f deploy/hetzner/compose.yml ps
docker compose -f deploy/hetzner/compose.yml logs --tail=80 customer admin
curl -fsS http://127.0.0.1:18000/health
```

افحص لوحة الإدارة محليًا فقط عن طريق SSH tunnel من ويندوز:

```powershell
ssh -i "D:\رايفل ستور\ramzon_ssh_new" -L 18000:127.0.0.1:18000 -L 18001:127.0.0.1:18001 root@91.99.178.49
```

ثم افتح محليًا `http://127.0.0.1:18000/buy` و`http://127.0.0.1:18001/`. **لا تعرض لوحة الإدارة دون تحقق من آلية الدخول**.

## 6) الإطلاق النهائي (بعد الاختبارات فقط)

- اعتمد عنوان موقع العملاء والنطاق المنفصل للوحة الإدارة، وجهز DNS ووكيل HTTPS (Caddy/Nginx) مع شهادات سليمة.
- اضبط `SESSION_COOKIE_SECURE=true` عند الانتقال إلى HTTPS، واختبر ملفات تعريف الارتباط.
- تأكد أن PostgreSQL لا يستمع على IP العام وأن 8000 و8001 محليان فقط، وأن إعدادات Docker/Firewall لا تسمح بتجاوز الحماية.
- اختبر أمان الإدارة، تدفق شراء واحد مضبوطًا، استلام SMS يدويًا، استخدام الكوبون، الأرصدة، سجل الطلبات، والعمليات المالية.
- عند وقت التحويل، أوقف **الكتابة** في النظام القديم مؤقتًا، خذ نسخة **أخيرة** من Neon، أعد الاستعادة على قاعدة جديدة محلية، وقارنها، ثم حوّل DNS/المسارات. لا تعتمد فقط على النسخة التجريبية التي قد تكون قديمة.
- راقب الأخطاء والتسويات قبل وقف Render/Neon/Vercel. احتفظ بخطة رجوع واضحة وبنسخ مستقلة خارج الخادم، مع اختبار الاستعادة عمليًا.
- امنع `docker compose down -v` لأنه يحذف مجلد بيانات PostgreSQL.

## متطلبات لم تُنجز في هذا الفرع
- بوابة HTTPS عامة وربط نطاقات نهائيًا.
- ترحيل Neon الفعلي والتحقق من البيانات على الخادم.
- تسويات الاحتفاظ 30 يومًا وإصلاح تحميل الكتالوج على دفعات من الخادم.
- تقرير/جدولة نسخ احتياطية مستقلة خارج Hetzner.
- فحص API المورد والدفع والتكاملات في بيئة اختبار معزولة.
