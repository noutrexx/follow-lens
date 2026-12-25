# Siteyi yayınlama

Herkese açık siteyi kendi alan adında yayınlamak için adımlar. Yerel panel ve tarayıcı bu pakete dahil değildir; `config.json` ve `data/` hiçbir zaman yüklenmez.

English: [web/README.md](../web/README.md)

## 1. Alan adını hostinge bağla

1. Alan adını aldığın yerde DNS / nameserver ayarını aç.
2. Hosting firmanın verdiği nameserver adreslerini yaz (genelde `ns1...` ve `ns2...`).
3. Hosting panelinde alan adını ekle. Yayılması birkaç dakikadan bir güne kadar sürebilir.

## 2. SSL'i aç

Paneldeki **SSL/TLS** ya da **Let's Encrypt** bölümünden alan adı için ücretsiz sertifika oluştur. Bunu dosyaları yüklemeden önce yap: site herkesi HTTPS'e yönlendirir, sertifika yoksa tarayıcı uyarı gösterir.

## 3. Paketi üret

Python ve Node.js gerekir. İlk seferde bir kez:

```bash
npm --prefix web ci
```

Sonra kendi adresinle:

```bash
python web/build.py --url https://alanadin.com
```

Sonuç `followlens-site.zip` dosyasıdır. Adresi yazmadan üretirsen sayfalar arama motorlarına kapalı olur.

## 4. Yükle

cPanel için; diğer panellerde adlar benzerdir:

1. **Dosya Yöneticisi**'ni aç, `public_html` klasörüne gir. İçinde eski dosyalar varsa önce yedekle.
2. **Yükle** ile `followlens-site.zip` dosyasını gönder.
3. ZIP'e sağ tıkla, **Extract / Çıkart** de. Dosyalar bir alt klasöre değil, doğrudan `public_html` içine çıkmalı.
4. **Ayarlar**'dan **gizli dosyaları göster**'i aç ve `.htaccess` dosyasının geldiğini kontrol et.
5. ZIP'i sunucudan sil.

## 5. Kontrol et

- `http://alanadin.com` kendiliğinden `https://` adresine geçiyor.
- `/app/`, `/demo/`, `/tr/guide/` ve `/tr/privacy/` açılıyor.
- Var olmayan bir adres sitenin kendi 404 sayfasını gösteriyor.
- `/app/` içinde kendi Instagram dosyan açılıyor.
- Telefonda da düzgün görünüyor.

500 hatası alırsan hosting `.htaccess` içindeki bir satırı desteklemiyordur. Dosyanın adını geçici olarak değiştir; site açılıyorsa hangi satır olduğunu hosting desteğine sor.

## 6. Google'a bildir

[Google Search Console](https://search.google.com/search-console)'da alan adını doğrula ve site haritası olarak `sitemap.xml` ekle.

## Güncelleme

3. ve 4. adımı tekrarla, dosyaların üzerine yaz. Ziyaretçilerin kayıtlı sonuçları kendi tarayıcılarında durduğu için etkilenmez.
