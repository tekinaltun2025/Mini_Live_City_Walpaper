# Mini Live City Wallpaper (Canlı Mini Şehir Duvar Kâğıdı)

[English](README.md) | **Türkçe**

Sürüm 2.0.3

Wayland üzerinde GNOME Shell 50 için canlı, izometrik 3B mini şehir duvar kâğıdı. Şehir bir kez Blender (Cycles) ile durağan görüntü olarak render edilir. Küçük bir GNOME Shell eklentisi yalnızca hareketli parçaları bunun üstünde canlandırır: arabalar, yayalar, yağmur, kar ve sallanan ağaçlar. Işık gerçek gün doğumu ve batımına göre değişir, hava durumu internetten gelir.

![Ana görsel](docs/img/hero.jpg)

## Özellikler

- **Gerçekçi 3B görünüm.** Blender Cycles ile Barselona ve İstanbul tarzında gerçekçi bir şehir olarak önceden render edilir: farklı gökdelenler, orta boy binalar, villa mahalleleri, parklar, göl parkı, dönme dolaplı lunapark, AVM, market, okul, üç farklı tarzda cami ve fütüristik bir stadyum.
- **Canlı trafik.** Araçlar (sedan, hatchback, SUV, taksi, panelvan, minibüs, otobüs, kamyon, motosiklet) ve insanlar, önceden render edilmiş küçük 3B sprite'lardır. Sokak ağında gider, binaların arkasında kaybolur, bina gölgesinde koyulaşır. İnsanlar yağmurda şemsiye açar, karda kalın giyinir. Parkların içindeki yollarda da insanlar yürür.
- **Gerçek zamanlı ışık.** Altı ışık evresi (gün doğumu, sabah, öğle, ikindi, gün batımı, gece) saate göre birbirine karışır. Gün doğumu ve batımı enlem ve boylamdan yerelde hesaplanır, internet gerekmez.
- **Canlı hava durumu.** Güneşli, parçalı bulutlu, bulutlu, yağmur, kar ve rüzgâr. Hava [Open-Meteo](https://open-meteo.com/) üzerinden çekilir (anahtar gerekmez). Her hava durumunun kendi render seti vardır (parçalı bulutlu, güneşli seti kullanır). Yağmur ve kar hareketli parçacıklardır, rüzgârda ağaçlar sallanır. Parçalı bulutlu günlerde şehrin üstünden yumuşak bulut gölgeleri geçer.
- **Mevsimler.** İlkbahar, yaz, sonbahar ve kış renkleri (kışın yapraksız ağaçlar).
- **Kilit ekranı.** Kilit ekranı güncel duvar kâğıdını hareketli ve daha az bulanık gösterir.
- **Mini City Studio.** Şehri değiştiren yerel bir web uygulaması: yeşillik, ev, bina, gökdelen boyu, yapılar, mevsim, seed. Ayrıca araba ve insan sayısı, hava ve gün saati anahtarları, kendi cümlenle istek yazma, önizleme ve render.
- **Kaynak dostu.** Pilde, tam ekran uygulamada ve genel bakışta hareket durur.

| Günün evreleri | Hava durumları |
|---|---|
| ![Evreler](docs/img/phases.jpg) | ![Hava](docs/img/weather.jpg) |

Yapılar (stadyum, üç cami, lunapark, okul):

![Yapılar](docs/img/landmarks.jpg)

Arabalar ve yayalar (önceden render edilmiş sprite'lar, 4 kat büyütülmüş, gündüz ve gece sürümleri):

![Sprite'lar](docs/img/sprites.png)

Mini City Studio:

![Studio](docs/img/studio.jpg)

## Nasıl çalışır

1. `tools/gen.js` (GJS), bir seed ve parametrelerden belirleyici bir şehir düzeni üretir: yol ağı, bloklar, binalar, ağaçlar, yapılar ve arabalar için sokak grafiği. Blender için `scene.json`, eklenti için `city.json` yazar.
2. `tools/render.py` (Blender), `scene.json`'u eklentinin 2:1 izdüşümüyle birebir örtüşen ortografik kamerayla render eder. Her hava için altı ışık evresini çeker. İkinci geçişte binaların maskesi çekilir, bu da arabaların binaların arkasından geçmesini sağlayan engel katmanı olur (`occ_*.png`). Rüzgâr için ağaçlar ayrı katmanda, üç sallanma karesi olarak render edilir.
3. `sprites/` içindeki araç ve yaya sprite'ları iki adımda üretilir: `tools/sprites.py` (Blender) büyük ham ızgaraları `raw/` içine render eder, `tools/paket.py` bunları kesip küçülterek `sprites/` içine yazar. `tools/golge.py`, render edilen her gündüz görüntüsünden bina gölgesi maskesi (`golge_*.png`) çıkarır.

```bash
~/.local/opt/blender-5.0.1-linux-x64/blender -b -P tools/sprites.py -- raw sunrise,morning,noon,afternoon,sunset,sunrises,mornings,noons,afternoons,sunsets,ov,night,rov,rnight,sov,snight
python3 tools/paket.py raw sprites
```
4. Eklenti (`extension.js` yükleyici ve `logic.js`), GNOME Shell'in arka plan grubunda katmanları çizer: şehir görüntüsü, sprite'lar, engel katmanı, parçacıklar. Tek, düşük sıklıklı bir zamanlayıcı (varsayılan 200 ms) aktörleri hareket ettirir.
5. `studio/`, yukarıdaki adımları saran, standart kütüphaneyle yazılmış bir Python web sunucusu ve tek sayfalık arayüzdür.

`extension.js` küçük bir yükleyicidir, her açılışta `logic.js`'i yeniden yükler. `logic.js`'i değiştirince `gnome-extensions disable minicity@tekinaltun && gnome-extensions enable minicity@tekinaltun` yeterlidir, çıkış/giriş gerekmez. Çıkış/giriş yalnızca `metadata.json` değişince gerekir.

## Gereksinimler

- Wayland üzerinde GNOME Shell 50 ile Ubuntu 26.04
- [Blender 5.0.1](https://www.blender.org/download/), `~/.local/opt/blender-5.0.1-linux-x64/` klasörüne açılmış
- ImageMagick 7 (`magick`)
- GJS, NumPy ve Pillow ile Python 3
- İsteğe bağlı: Studio'daki "ne istersin" kutusu için `claude` CLI (yoksa basit anahtar kelime eşleştirmesine döner)

**Yalnızca yazarın makinesinde denendi:** 32 çekirdekli bir masaüstünde, ölçek 1.0 ile tek bir 5120x1440 monitör. Monitörün en-boy oranı render edilen şehirle uyuşmazsa eklenti katmanı gizler. Başka bir monitör için o boyutla üretim ve render gerekir (`gjs -m tools/gen.js GENİŞLİK YÜKSEKLİK SEED`). Diğer kurulumlar denenmedi.

## Kurulum

```bash
git clone https://github.com/tekinaltun2025/Mini_Live_City_Walpaper \
  ~/.local/share/gnome-shell/extensions/minicity@tekinaltun
cd ~/.local/share/gnome-shell/extensions/minicity@tekinaltun
```

Render edilmiş görüntüler depoda yoktur (toplam yaklaşık 1 GB). Önce yerelde render edilmeleri gerekir. 32 çekirdekli makinede tüm setler yaklaşık 3 saat sürer:

```bash
bash tools/render_all.sh clear          # yalnızca güneşli set
bash tools/render_all.sh                # tüm hava durumları
```

Duvar kâğıdını render edilen görüntüye ayarla, GNOME'un eklentiyi yüklemesi için bir kez çıkış/giriş yap ve eklentiyi aç:

```bash
D=~/.local/share/gnome-shell/extensions/minicity@tekinaltun
dconf write /org/gnome/desktop/background/picture-uri "'file://$D/city.png'"
dconf write /org/gnome/desktop/background/picture-uri-dark "'file://$D/city.png'"
gnome-extensions enable minicity@tekinaltun
```

Eklenti yalnızca geçerli duvar kâğıdı yolu `/minicity@tekinaltun/city.png` ile bitiyorsa hareket eder.

## Mini City Studio

```bash
studio/run.sh        # yerel sunucuyu başlatır ve http://127.0.0.1:8765 adresini açar
```

- Yeşillik, ev, bina ve gökdelen boyu fader'ları; mevsim, seed ve yapı anahtarları. Bunlar render ister.
- Araba, insan, hız, hareket akıcılığı, parklar, pilde durdurma, kilit ekranı, güneşi izle, sabit saat, hava modu ve konum. Bunlar render istemeden anında uygulanır.
- "Sakin, çok yeşil bir mahalle, az araba, sonbahar" gibi bir cümleyi ayarlara çeviren metin kutusu.
- Hızlı önizleme (yaklaşık 30 saniye), render kapsamı (hangi havalar), kalite (taslak, normal, yüksek), süre tahmini, ilerleme ve durdurma.
- Hazır ayarlar ve adlandırılmış profiller.

Sunucu yalnızca 127.0.0.1'i dinler ve başka ana makinelerden gelen istekleri reddeder.

## Ayarlar (`config.json`)

| Anahtar | Anlamı |
|---|---|
| `tickMs` | Animasyon adımı (ms). Düşük değer daha akıcı ve daha çok işlemci kullanır (varsayılan 200) |
| `cars`, `people` | Hareketli araba ve yaya sayısı |
| `speed`, `pedSpeed` | Hız aralıkları |
| `parkPeople` | Parklarda yürüyen insanlar |
| `pauseOnBattery` | Pilde animasyonu durdur |
| `weather` | `auto` (Open-Meteo), `off` veya sabit `clear`, `partly`, `cloudy`, `rain`, `snow`, `wind` |
| `timeOfDay` | `true` güneşi izler, `false` `fixedPhase` kullanır |
| `fixedPhase` | `sunrise`, `morning`, `noon`, `afternoon`, `sunset`, `night` |
| `lockScreen` | Duvar kâğıdını kilit ekranında hareketli ve daha az bulanık göster |
| `lockBlur` | Kilit ekranı bulanıklığından kalan oran (varsayılan 0.25) |
| `lat`, `lon` | Gün doğumu, batımı ve hava için konum (varsayılan: İstanbul, kendi konumunu yaz) |

Hava verisi: [Open-Meteo.com](https://open-meteo.com/). Yalnızca `config.json`'daki enlem ve boylam gönderilir.

## Performans (yazarın makinesinde ölçüldü)

- 30 görüntü seti ve 18 ağaç karesinin tam render'ı: yaklaşık 2 sa 55 dk (aynı anda başka işler de çalışırken).
- Varsayılan 200 ms'de animasyon (1.0 sprite'ları ve mantığıyla ölçüldü), eklenti kapalıyken göre yaklaşık bir işlemci çekirdeğinin 5 puanı kadar daha fazla işlemci kullanır (100 ms'de yaklaşık 8, 500 ms'de 2,5). Ölçümler gürültülüydü, kaba değerler olarak al.
- GPU belleği ölçülmedi.

## Bilinen sınırlar

- Yalnızca tek makinede ve tek monitör düzeninde denendi (yukarıya bak).
- Kilit ekranı animasyonu GNOME Shell'in iç yapısına dayanır, başka GNOME sürümlerinde bozulabilir.
- Eklenti `unlock-dialog` oturum modunu bildirir, bu yüzden kilit ekranında da çalışır.
- İki dock eklentisi açıksa (örneğin Ubuntu Dock ve Dash to Dock), GNOME ekranı kilitlerken hata kaydı yazar. Bunlar bu projeden gelmez.
- Rüzgârda sallanma, ayrı render edilmiş ağaç katmanının üç kareli geçişidir, bu yüzden hafif bir etkidir.
- Render edilmiş görüntüler depoda yok. Üretmek için Blender ve yaklaşık üç saat gerekir.

## Depo yapısı

```
extension.js, logic.js, metadata.json, config.json   GNOME Shell eklentisi
city.json, scene.json                                 üretilmiş düzen (örnek: seed 7)
sprites/                                              araç, yaya ve yağış sprite'ları
tools/                                                üretici, Blender betikleri, render ve ölçüm betikleri
studio/                                               Mini City Studio (server.py, index.html, run.sh)
docs/img/                                             ekran görüntüleri
```

## Lisans

Henüz bir lisans seçilmedi. Eklenene kadar tüm haklar yazara aittir.
