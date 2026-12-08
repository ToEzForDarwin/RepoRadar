# Repo Radar

Ekranın sağında duran küçük bir pencere. GitHub'daki en iyi repoları konu başlıklarına göre gösterir. Her 6 saatte bir kendini günceller ve bir listeye yeni repo girince Windows bildirimi gönderir.

## Gerekenler
- Python 3. Yoksa terminalde: `winget install -e --id Python.Python.3.12 --scope user` (yönetici izni istemez). Ek paket gerekmez.
- Microsoft Edge (Windows'ta hazır gelir). Pencere Edge'in "uygulama modu"yla açılır.

## Kurulum
1. `repo-radar.zip` dosyasını istediğin bir klasöre çıkar, örneğin `C:\Users\<sen>\RepoRadar`.
2. `Baslat.bat` dosyasına çift tıkla. Sağda dar bir pencere açılır.
3. İlk güncelleme **2-3 dakika** sürer (GitHub şifresiz kullanımda dakikada 10 aramaya izin veriyor). Pencerede "Güncelleniyor..." yazar.
4. Windows açılınca kendiliğinden başlasın istersen bir kez `Baslangica_ekle.bat` çalıştır.

Sağ alttaki bildirim alanında mavi bir radar simgesi çıkar. Tıklayınca pencere açılır; sağ tıkta **Şimdi yenile**, **Güncellemeleri denetle** ve **Çıkış** var. "Güncellemeleri denetle" yeni sürüm varsa indirip kendini yeniden başlatır, panel de kendiliğinden yenilenir. Pencereyi kapatsan da program simgede çalışmaya devam eder. Simge gizli simgeler (^) içinde kalırsa sürükleyip görev çubuğuna bırakabilirsin.

İlk açılışta simge için `pystray` ve `pillow` paketleri otomatik kurulur (internet gerekir).

## Sekmeler
- **Projelerim**: her projenin GitHub reposundan **canlı** durum (son commit, son build sonucu, açık issue/PR, milestone ilerlemesi). 2 dakikada bir yenilenir; build bitince bildirim gelir. Durum, ilerleme ve sıradaki adımı karttaki "düzenle" ile değiştirirsin. Yeni proje eklemek için listenin altındaki **+ Proje ekle** (ad, GitHub reposu, özet); kaldırmak için kartta "düzenle" > "projeyi kaldır".
  - **Kategoriler**: projeler türüne göre gruplanır (🌐 Web sitesi, 🎮 Oyun, 📱 Uygulama, 📦 Diğer). Canlı sitesi olan grup en üstte. Gruplar ve kartlar başlığa tıklayınca açılıp kapanır; kapalı kartta tek satır özet (site açık mı, son değişiklik, build) görünür. Tür "düzenle"den değiştirilir. Açık/kapalı durumu hatırlanır.
  - **Canlı site**: projeye site adresi eklersen (eklerken ya da "düzenle" ile) 5 dakikada bir siteye bakılır: açık mı, kaç ms'de cevap verdi, son 24 saatte yüzde kaç açıktı, son kesinti ne zaman. Site kapanınca ve tekrar açılınca bildirim gelir. Siteye sadece normal bir ziyaretçi gibi bir istek atılır, hiçbir şey yazılmaz. Adres JSON dönerse (`{"status": "ok", "aktif_kullanici": 7}`) `status` "ok" değilse site kapalı sayılır, `aktif_kullanici` (ya da `active_users`) varsa kartta "Şu an aktif kişi" ve son 24 saatin en yükseği görünür. Sayı gizliyse kartta "düzenle" > **Site anahtarı**'na anahtarı yaz; uygulama onu `Authorization: Bearer <anahtar>` ve `X-Saglik-Anahtar` başlıklarıyla gönderir. Anahtar sadece bu bilgisayarda `projects.json`'da durur, panele geri gönderilmez. Cevapta `"sunucu": {"cpu": 12, "ram": 45, "disk": 60, "yuk": 0.4, "acik_saat": 130}` varsa kartta sunucu CPU/RAM/Disk yüzdeleri (80+ sarı, 90+ kırmızı), yük ve ne kadardır açık olduğu görünür; disk %90, RAM veya CPU %95'i geçince bir kez bildirim gelir.
  - **Aktiflik ve son güncellemeler**: son değişikliğin ne zaman yapıldığı, son 30 günde kaç commit atıldığı ve son 5 commit mesajı.
  - **Güncelleme notları**: repoda GitHub Release varsa son 3 sürümün notları, yoksa `CHANGELOG.md` dosyasının başı.
- **Proje notları**: her proje kartında son 5 not ve not yazma kutusu (Ctrl+Enter). Notlar reponda "📝 Proje notları" adlı tek bir issue'ya yorum olarak kaydedilir; ilk notta issue kendiliğinden açılır. Telefondaki GitHub uygulamasından da okuyup yazabilirsin. Yazmak için token'da Issues izni "Read and write" olmalı (diğer izinler Read-only kalabilir). Bu issue açık issue sayısına dahil edilmez.
- **Benim repolarım**: GitHub hesabını bağlarsan gizliler dahil kendi repoların. Fine-grained token: Actions, Contents, Pull requests için Read-only, proje notu yazacaksan Issues için Read and write; token `data/token.txt` içinde sadece bu bilgisayarda durur.

## Claude skill'leri
Yeni **Claude skill'leri** sekmesi GitHub'daki en popüler skill repolarını listeler (eski kurulumlarda ilk açılışta `categories.json`'a bir kez eklenir; silersen geri gelmez).
- **Claude notu**: en popüler 20 skill reposunun kodu indirilip incelendi. Her biri için ne işe yaradığı, sana faydası, gizli bedeli (telemetri, ücretli katman, otomatik çalışan hook, riskli kurulum) ve iş bilgisayarına uygun olup olmadığı yazar. Karar: Dene / Dikkatli dene / Gerek yok. Notlar `notes.json` içinde, elle yazıldı; listeye sonradan giren repolarda not olmaz.
- **🧪 Dene**: kurulum komutlarını kopyalanabilir şekilde gösterir ve repoyu otomatik tarar (hook, MCP sunucusu, kurulum betiği, npm). Tarama sadece dosya adlarına bakar, insan yorumu değildir. Hiçbir şeyi senin yerine kurmaz.

## Sorunlar
Bir şey ters giderse (internet yok, GitHub hatası, güncelleme inemedi) pencerenin üstünde turuncu bir **⚠ sorun** kutusu çıkar. "göster" son hataları listeler, "temizle" kapatır. Ayrıntılar `data\radar.log` içinde.

## Ayarlar (`categories.json`)
- `refresh_hours`: kaç saatte bir güncellensin (varsayılan 6).
- `top_n`: her kategoride kaç repo (varsayılan 20).
- `widget_width`: pencere genişliği.
- `categories`: kategori ekle veya çıkar. Her sorgu GitHub arama dilinde, örneğin `topic:flutter`.
- `github_token`: isteğe bağlı. Boş da çalışır; token koyarsan güncelleme 3 kat hızlanır.

## Neyi gösterir, neyi göstermez
- Yıldız, 7 günlük yıldız artışı, lisans, son güncelleme ve açıklama canlıdır.
- Kartlardaki renkli işaretler (Aktif, Durgun, Lisans yok, Hızlı yükseliyor) otomatik kurallardır, insan yorumu değildir.
- Elle yazılmış dürüst yorumlar sadece 3D repolarında var (`notes.json`). Başka repolara da not ekleyebilirsin.
- 7 günlük artış, program birkaç gün çalıştıktan sonra dolmaya başlar.
- Kategoriler GitHub "topic" etiketlerine göre çalışır. Etiketi olmayan iyi bir repo listede çıkmayabilir.

## İş bilgisayarında
Program sadece `api.github.com` adresine bağlanır ve sadece kendi klasörüne yazar. Yönetici izni istemez. Yine de şirket kuralları Python çalıştırmayı veya Başlangıç klasörünü kısıtlıyorsa çalışmayabilir.
