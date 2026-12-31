# VTON 3D: thử áo trên ma-nơ-canh 3D

Trang `/store/try-on-3d`. Khách nhập 4 số đo, trình duyệt dựng một ma-nơ-canh 3D, mặc lên đó chiếc áo theo bảng size của sản phẩm và phủ ảnh chụp thật của áo lên bề mặt.

Tài liệu đối chiếu với mã nguồn trong `frontend/lib/demo-upper/` và `frontend/components/demo-upper/`. Phần thử đồ bằng AI xem [VTON_2D.md](VTON_2D.md).

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Công cụ, framework, thư viện](#2-công-cụ-framework-thư-viện)
3. [Cấu trúc mã nguồn](#3-cấu-trúc-mã-nguồn)
4. [Luồng hoạt động](#4-luồng-hoạt-động)
5. [Từ ảnh sản phẩm đến mô hình 3D](#5-từ-ảnh-sản-phẩm-đến-mô-hình-3d)
6. [Số đo, bảng size và độ vừa](#6-số-đo-bảng-size-và-độ-vừa)
7. [Dựng ma-nơ-canh](#7-dựng-ma-nơ-canh)
8. [Dựng áo](#8-dựng-áo)
9. [Phủ ảnh lên áo](#9-phủ-ảnh-lên-áo)
10. [Hiển thị](#10-hiển-thị)
11. [Danh sách thuật toán và kỹ thuật](#11-danh-sách-thuật-toán-và-kỹ-thuật)
12. [Kiểm thử, cách chạy, giới hạn](#12-kiểm-thử-cách-chạy-giới-hạn)

---

## 1. Tổng quan

**Điểm quan trọng nhất: hình 3D không được tái tạo từ ảnh.** Không có AI, không có quét 3D, không có photogrammetry, không dùng file mô hình `.glb`.

| Thứ trên màn hình | Được tạo ra từ đâu |
|---|---|
| Hình dạng ma-nơ-canh | 4 số đo của khách + tỉ lệ cơ thể giả định, tính bằng hình học |
| Kích thước áo | Bảng size của sản phẩm |
| Hình dạng áo (cổ, tay, gấu) | Sinh bằng code, ảnh mặt trước chỉ **chỉnh nhẹ** kiểu dáng |
| Màu, hoa văn, chi tiết áo | Ảnh sản phẩm được tách nền rồi phủ lên bề mặt |

Toàn bộ tính toán chạy trong trình duyệt. Backend chỉ cấp dữ liệu sản phẩm (`GET /products/by-slug/{slug}`) và file ảnh. Nếu mở trang không kèm `?product=`, trang dùng áo mẫu và không gọi backend.

## 2. Công cụ, framework, thư viện

| Lớp | Công cụ | Phiên bản | Vai trò |
|---|---|---|---|
| Framework web | Next.js (App Router) | 16.2.6 | Route `/store/try-on-3d`, `dynamic(..., { ssr: false })`, rewrite `/storage/...` |
| UI | React | 19 | Component, `useMemo`, `useDeferredValue` |
| Ngôn ngữ | TypeScript | 5.7.3 | Toàn bộ thuật toán viết tay |
| Đồ họa 3D | three.js | ^0.187 | `BufferGeometry`, material, texture, camera; `mergeGeometries` từ `three/addons` |
| Cầu nối React ↔ three | @react-three/fiber | ^9.8.2 | `Canvas`, khai báo scene bằng JSX |
| Tiện ích 3D | @react-three/drei | ^10.7.9 | `View`, `View.Port`, `OrbitControls`, `PerspectiveCamera` |
| Đồ họa nền | WebGL + GLSL | | Shader ma-nơ-canh và shader phủ ảnh |
| Xử lý ảnh | Canvas 2D API | | Đọc điểm ảnh (`getImageData`); thuật toán tách nền tự viết, không dùng OpenCV |
| Giao diện | Tailwind CSS 4, lucide-react | | Bố cục, icon |
| Kiểm thử | Vitest | ^3 | 9 file trong `frontend/tests/demo-upper` |

## 3. Cấu trúc mã nguồn

**Thuật toán** (`frontend/lib/demo-upper/`, phần lớn là hàm thuần, test được không cần trình duyệt):

| File | Nội dung |
|---|---|
| `productFit.ts` | Đọc bảng size, chọn size, chọn ảnh theo màu và góc chụp |
| `measurementValidation.ts` | Kiểm tra 4 số đo |
| `demoPresets.ts`, `demoCatalog.ts`, `types.ts` | Dáng mẫu, áo mẫu, kiểu dữ liệu |
| `bodySections.ts` | Tỉ lệ độ cao cơ thể, kích thước tay |
| `ellipse.ts` | Mặt cắt siêu elip |
| `ringInterpolation.ts` | Nội suy PCHIP giữa các mặt cắt |
| `bodyGeometry.ts` | Mô hình tham số của thân và tay |
| `bodyField.ts` | Trường khoảng cách có dấu của cả ma-nơ-canh, đo vòng |
| `surfaceNets.ts` | Biến trường thành lưới tam giác |
| `garmentGeometry.ts` | Dựng thân áo, tay, cổ, gấu; tính áp lực; tô màu chật |
| `garmentPhotos.ts` | Tách nền, phân tích hình dạng ảnh, đoán góc chụp |
| `photoRegistration.ts` | Phân tích kiểu dáng từ ảnh, căn ảnh vào lưới (UV) |
| `photoMaterial.ts` | Shader trộn ảnh |
| `ringsToGeometry.ts`, `useDisposableGeometry.ts` | Nối vòng thành lưới, giải phóng bộ nhớ GPU |
| `fitHints.ts` | Gợi ý độ vừa bằng chữ |
| `cameraAngles.ts` | 4 góc nhìn cố định |
| `geometryDiagnostics.ts` | Kiểm tra lưới hỏng (NaN, tam giác suy biến) |

**Giao diện** (`frontend/components/demo-upper/`): `TryOn3DPage` (điều phối), `ViewerClient`, `UpperBodyScene`, `Mannequin`, `Tshirt`, `FourViewsPanel`, `useGarmentPhotos`, `MeasurementsPanel`, `BodyPresetButtons`, `SizeSwitcher`, `FitHints`, `DisplaySettings`.

**Phía admin:** `components/admin/angle-slots.tsx` cho tải 4 ảnh góc.

## 4. Luồng hoạt động

```
Admin tải 4 ảnh góc (Front / 45° / Side / Back) + bảng size
                              │
Khách bấm "3D fit check" ở trang sản phẩm
                              │  /store/try-on-3d?product=&color=&size=
                              ▼
        GET /products/by-slug/{slug}
                              │
              productFit.resolveProductFit
          ┌───────────────────┴───────────────────┐
          ▼                                       ▼
   NHÁNH KÍCH THƯỚC                          NHÁNH ẢNH
   parseSizeChart                        pickColorPhotos
   fitSizeOptions                        useGarmentPhotos:
          │                                tải → tách nền → đoán góc
          │                                → texture + đường viền
          │                                       │
   4 số đo ─► validateMeasurements                │
          │                                       ▼
          ▼                          phân tích ảnh mặt trước:
   buildBodyModel                    tay dài/ngắn, phom, cổ, áo lửng
          │                                       │
          ├──► createBodyField ─► surfaceNets     │
          │         (lưới ma-nơ-canh)             │
          ▼                                       ▼
   buildGarmentModel ◄──────────── chỉnh nhẹ kiểu dáng
          ▼
   buildGarmentDisplay  (áp lực, nếp vải, tay, cổ, gấu)
          ▼
   buildGarmentGeometry (lưới + màu đỉnh)
          ▼
   registerPhoto (tính UV cho từng ảnh) ─► createPhotoMaterial (shader)
          ▼
   three.js: 1 khung chính xoay được + 4 khung góc cố định
```

Khi nào tính lại:

| Sự kiện | Phải tính lại |
|---|---|
| Đổi số đo | Ma-nơ-canh và áo (lưới thô trước, lưới mịn sau 250 ms đứng yên) |
| Đổi size | Chỉ áo |
| Đổi màu / sản phẩm | Tải và xử lý ảnh, rồi áo |
| Đổi độ trong suốt, ẩn/hiện, góc nhìn | Không dựng lại lưới |

---

## 5. Từ ảnh sản phẩm đến mô hình 3D

Đây là toàn bộ đường đi của một tấm ảnh, từ lúc admin tải lên tới lúc nó nằm trên áo 3D.

### Bước 1. Admin tải ảnh theo góc

Trong trang sản phẩm của admin có khối **3D angle photos**. Mỗi màu có 4 ô. Hệ thống không cần cột mới trong CSDL, mà đánh dấu bằng `kind` và `sort_order` sẵn có (`ANGLE_SLOTS`):

| Ô | `kind` | `sort_order` |
|---|---|---|
| Front | `vton_garment` | 900 |
| 45° | `flat_lay` | 901 |
| Side | `catalog` | 902 |
| Back | `catalog` | 903 |

Nên chụp cùng một áo, nền trơn, cùng độ cao máy và khung hình, thấy rõ cổ, cửa tay và gấu. Ảnh các ô này được ẩn khỏi gallery ngoài cửa hàng (`storefrontGallery`).

### Bước 2. Chọn ảnh cho màu khách xem

`pickColorPhotos` thử lần lượt: ảnh của đúng màu → ảnh không gắn màu → ảnh của màu khác. Sản phẩm cũ không theo quy ước ô vẫn dùng được: tối đa 3 ảnh chưa rõ góc sẽ được đoán góc ở bước 5. Nếu phải mượn ảnh màu khác, ảnh giữ **nguyên màu gốc** và trang báo cho khách; hệ thống không tô lại màu (chú thích trong code còn ghi "recolour" nhưng chưa làm).

### Bước 3. Tải ảnh và đọc điểm ảnh

`useGarmentPhotos.loadPixels`:

1. URL MinIO được đổi sang cùng origin `/storage/<bucket>/...` (`toSameOriginImage`, rewrite trong `next.config`). Nếu không, canvas bị "taint" và trình duyệt cấm đọc điểm ảnh.
2. Thu nhỏ để cạnh dài ≤ 1024 px.
3. Vẽ lên `<canvas>`, lấy mảng RGBA bằng `getImageData`.

### Bước 4. Tách áo khỏi nền (`garmentMask`)

Kết quả là mặt nạ nhị phân: 1 = áo, 0 = nền.

1. **Ước lượng màu nền** (`borderColor`): trung bình màu các điểm ở viền ảnh.
2. **Flood fill từ viền** (dùng ngăn xếp, lân cận 4): điểm là nền nếu lệch màu nền ≤ 26 ở cả ba kênh hoặc gần trong suốt. Chỉ nền **nối liền với viền** bị xóa, nên chi tiết sáng bên trong áo được giữ.
3. **Vá khe hở**: viền áo màu tương phản hay chạm nền làm flood fill "ăn" vào trong. Theo từng cột và từng hàng, khe ngắn (≤ 1,8% chiều cao, ≤ 1,2% chiều rộng) nằm giữa hai phần vải và không trong suốt được lấp lại.
4. **Co mặt nạ 2 px** (`erodeMask`, phép erosion) để bỏ viền răng cưa pha màu nền, tránh viền sáng trên áo 3D.

Ảnh bị loại nếu hộp bao của áo nhỏ hơn 5% diện tích ảnh.

### Bước 5. Đoán góc chụp (`classifyViews`)

Chỉ dùng cho ảnh chưa được gán ô. Hai đặc trưng: **tỉ lệ rộng/cao** của hộp bao và **độ đối xứng gương** (`mirrorSymmetry`: phần giao chia phần hợp của mặt nạ với ảnh lật của nó).

- **Side**: ảnh hẹp nhất, với tỉ lệ < 0,62 lần ảnh mặt trước.
- **Back**: ảnh đối xứng nhất trong số còn lại (nếu chỉ còn một ảnh thì phải đạt ≥ 0,86).
- **45°**: ảnh còn lại.

### Bước 6. Chuẩn bị texture và đường viền

- `bleedBackground`: loang màu áo ra ngoài viền 6 vòng, phần còn lại tô màu trung bình của áo. Nhờ vậy khi lưới 3D không trùng khít đường viền trong ảnh, nó không lấy phải màu nền trắng.
- Tạo `CanvasTexture` (không gian màu sRGB).
- `tracePhotoRows`: chia áo thành **128 hàng ngang**, mỗi hàng ghi mép trái và mép phải; thêm mảng điểm thấp nhất của mỗi cột. Đây là "bản đồ đường viền" dùng cho bước 7 và 9.

### Bước 7. Đọc kiểu dáng từ ảnh mặt trước

Các phép đo trên đường viền, không dùng học máy. Không chắc thì trả về `null` và giữ mặc định.

| Hàm | Phát hiện | Cách làm và ngưỡng |
|---|---|---|
| `cuffRow` | Vị trí cửa tay áo ngắn | Hàng mà bề rộng co đột ngột nhất (> 8% bề rộng lớn nhất) |
| `detectFrontSleeve` | Tay dài hay ngắn | So đáy hai dải ngoài cùng với gấu giữa (lấy trung vị 3 cột). Độ rũ/chiều dài thân ≥ 0,72 là dài; ≤ 0,52 và thấy cửa tay là ngắn |
| `measureFrontCut` | Phom thân | Bề rộng ngực, eo (hàng 77%), gấu (hàng 94%), lấy trung bình 5 hàng; chỉ nhận khi eo/ngực trong 0,72–1,14 và gấu/ngực trong 0,72–1,24. Bỏ qua nếu là áo tay dài |
| `hasRaisedCollar` | Cổ bẻ (polo) | Đỉnh hẹp (≥ 24% bề rộng ngay sát mép trên) rồi mở dần xuống vai |
| `isCompactFittedTee` | Áo ôm ngắn | Rộng/cao ≥ 0,91, eo/ngực < 0,97, gấu loe hơn eo ≥ 2,5% |

### Bước 8. Đưa kết quả vào hình học

| Điều chỉnh | Điều kiện | Giới hạn |
|---|---|---|
| Chiều dài thân và tay theo tỉ lệ trong ảnh (`dimensionsFromFrontPhoto`) | Sản phẩm dùng bảng size chuẩn hoặc áo mẫu | Thân 0,78–1,14 lần, tay 0,72–1,16 lần giá trị bảng |
| Đổi tay dài ↔ ngắn (`sleeveLengthFromFrontPhoto`) | Ảnh mâu thuẫn với bảng size (ngưỡng tay dài: 42 cm) | Dài 48–75 cm, ngắn 8–34 cm |
| Phân lại rộng/sâu ở eo và gấu (`sectionsFromPhoto`) | Có `photoCut` | Rộng ±6%, **giữ nguyên chu vi** của bảng size |
| Xem trước dạng áo lửng | Bảng chuẩn và tên sản phẩm có "crop/áo lửng" hoặc ảnh cho thấy áo ôm ngắn | Gấu nâng lên quanh eo |
| Kiểu cổ tròn / polo / theo ảnh | Tên, danh mục, mô tả có "polo" hoặc `hasRaisedCollar`; khách đổi được trong Display settings | |

Lời khuyên size **luôn tính theo bảng size**, không theo các điều chỉnh hiển thị này. Khi bản xem trước được căn theo ảnh, nút tô đỏ vùng chật bị tắt.

### Bước 9. Phủ ảnh lên lưới

Sau khi lưới áo đã dựng (mục 8), mỗi ảnh được căn vào lưới để tính tọa độ texture, rồi shader trộn bốn ảnh. Chi tiết ở [mục 9](#9-phủ-ảnh-lên-áo).

---

## 6. Số đo, bảng size và độ vừa

### Số đo của khách (`measurementValidation.ts`)

| Trường | Khoảng (cm) | Mặc định (nam) |
|---|---|---|
| Chiều cao | 150–195 | 170 |
| Vòng ngực | 78–120 | 92 |
| Vòng eo | 62–110 | 76 |
| Rộng vai | 36–50 | 42 |

Chấp nhận dấu phẩy thập phân. Ô trống, chữ, hoặc ngoài khoảng đều có thông báo riêng; hình vẫn dựng bằng giá trị hợp lệ gần nhất, không bao giờ nhận NaN hay vô cực. Có nút chọn dáng nhanh (Small / Medium / Broad, riêng cho nam và nữ).

### Bảng size (`parseSizeChart`, `rowToGarment`)

- Nhận hai dạng JSON: `{unit, measurements:[{size, chest, ...}]}` hoặc `{S:{...}, M:{...}}`.
- Nhận nhiều tên cột, cả tiếng Việt không dấu (`nguc`, `vong_nguc`, `eo`, `gau`, `vai`, `dai_ao`, `dai_tay`).
- `"94-98"` lấy trung bình; đơn vị inch nhân 2,54; ngực < 70 được hiểu là đo phẳng nên nhân đôi.
- Ngực ngoài 70–180 cm thì bỏ dòng. Thiếu các cột khác thì suy ra từ ngực, ví dụ vai = ngực × 0,431.

Sản phẩm không có bảng size thì dùng bảng mẫu và trang ghi rõ. Cách tạo bảng chuẩn theo loại đồ: [BANG_SIZE_THEO_LOAI_DO.md](BANG_SIZE_THEO_LOAI_DO.md).

### Độ vừa

**Áp lực** tại mỗi điểm = bán kính thân − bán kính áo (cùng góc, cùng độ cao). Dương là chật, âm là dư. Áp lực được giảm dần về 0 ở đường cổ, vì cổ áo vốn tựa vào cổ.

Gợi ý bằng chữ (`fitHints.ts`) dựa trên hiệu **áo − người**:

| Hiệu (ngực, eo) | Gợi ý |
|---|---|
| < 0 cm | Tight |
| 0 đến < 4 | Close fit |
| 4 đến 12 | Regular fit |
| > 12 | Relaxed fit |

Vai: hẹp hơn > 1 cm là chật; rộng hơn > 3 cm là vai rơi.

Áo nhỏ hơn người **không bị nới cho vừa**. Khách bật tùy chọn trong Fit guide để tô đỏ vùng chật: đậm dần tới mức tối đa (trộn 62%) khi áp lực đạt 3 cm, có làm mờ 3×3 để không loang lổ.

---

## 7. Dựng ma-nơ-canh

### 7.1. Mốc độ cao (`bodyLevels`)

Gốc y = 0 ở điểm cao nhất của vai sát cổ; mỗi mốc là một tỉ lệ của chiều cao H.

| Mốc | Vai | Nách | Ngực | Dưới ngực | Eo | Hông | Đáy |
|---|---|---|---|---|---|---|---|
| Nam (× H) | 0,03 | 0,075 | 0,105 | 0,17 | 0,25 | 0,31 | 0,345 |

Dáng nữ hạ ngực (0,116), dưới ngực (0,160), nâng eo (0,232), đáy 0,36.

Số đo không nhập được suy ra: hông = 0,55 × ngực + 0,5 × eo (nữ cộng thêm 14 cm); bán kính tay = 4,1 + (ngực − 92) × 0,035, giới hạn 3,4–5,4; chiều dài tay = 0,3 × H.

### 7.2. Mặt cắt siêu elip (`ellipse.ts`)

Thân là một chồng 11 mặt cắt ngang (đỉnh cổ, chân cổ, gốc vai, cơ thang, vai, nách, ngực, dưới ngực, eo, hông, đáy). Mỗi mặt cắt là đường cong:

```
|x/a|^n + |z/b|^n = 1        b = a × tỉ lệ sâu
r(θ) = ( |cos θ / a|^n + |sin θ / b|^n )^(-1/n)
```

lấy 96 điểm theo góc. n = 2 là elip; thân dùng n = 2,3. Tỉ lệ sâu/rộng: nách 0,72; ngực 0,76; dưới ngực 0,75; eo 0,75; hông 0,72.

**Chu vi đúng bằng số đo:** khi tỉ lệ b/a cố định, mặt cắt co giãn đồng dạng nên chu vi tỉ lệ thuận với a. Vì vậy `solveSuperellipse` tính chu vi đa giác với a = 1 rồi chia, không cần tìm nghiệm lặp.

Mặt cắt ngực được tạo thêm hai khối phía trước bằng hàm Gauss theo góc (nữ đầy hơn), rồi **co lại** để dây đo quanh nó vẫn đúng số nhập.

### 7.3. Nội suy PCHIP (`ringInterpolation.ts`)

Bán kính giữa các mặt cắt được nội suy theo chiều cao, riêng cho từng góc, bằng **spline Hermite bậc ba đơn điệu** (độ dốc Fritsch–Butland: trung bình điều hòa có trọng số, bằng 0 tại cực trị). Đường cong trơn và không bao giờ vọt quá hai mặt cắt kề bên, nên không sinh "bụng" giả hay eo thắt quá mức.

Thêm hai hiệu chỉnh nhỏ: ngực trước đầy hơn và lưng trên phẳng hơn (`torsoShapeFactor`, thay đổi chu vi < 0,3%), trục thân hơi cong ở cổ và thắt lưng (`torsoCenterZ`).

### 7.4. Trường khoảng cách có dấu (`bodyField.ts`)

Cả ma-nơ-canh là một hàm f(x, y, z): âm là bên trong, dương là bên ngoài.

- **Thân:** bảng bán kính dựng sẵn mỗi 0,25 cm; `d = (ρ − R) / √(1 + R'²)` để giá trị gần với khoảng cách thật trên vai dốc.
- **Cắt đỉnh cổ và đáy:** bằng smooth-max, bo tròn 1,4 cm và 5 cm.
- **Tay:** ống cong có bán kính thay đổi theo hồ sơ (cơ delta, bắp tay, khuỷu, cẳng tay, cổ tay); bàn tay ghép từ 3 ellipsoid (lòng tay, các ngón, ngón cái).
- **Vai:** một ellipsoid làm chỏm vai tròn.
- **Hợp khối bằng smooth-minimum** đa thức:

```
h = max(k − |a − b|, 0) / k
smin(a, b) = min(a, b) − h² × k / 4        (k = 1,8 cm ở chỗ tay nối thân)
```

Nhờ đó vai, nách, cổ liền mạch thay vì là các ống cắm vào nhau.

### 7.5. Naive Surface Nets (`surfaceNets.ts`)

Biến trường thành lưới tam giác:

1. **Lấy mẫu** trên lưới đều. Chia khối 4×4×4; khối nào tâm cách xa bề mặt thì bỏ qua, không lấy mẫu từng điểm (tăng tốc).
2. **Gỡ mặt mơ hồ:** mặt ô có dấu xen kẽ (+ − + −) gây cạnh không manifold; đẩy nhẹ góc yếu nhất qua 0.
3. **Một đỉnh mỗi ô** bị bề mặt cắt qua, đặt tại trung bình các giao điểm trên cạnh.
4. **Một tứ giác mỗi cạnh lưới** đổi dấu, quay mặt ra ngoài.
5. **Chiếu đỉnh lên bề mặt** bằng tối đa 4 bước Newton theo gradient (sai phân trung tâm, ε = 0,05); pháp tuyến lấy từ gradient nên tô bóng trơn.

Kết quả là **một lưới kín duy nhất**, đổi từ cm sang mét. Bước lưới 0,85 cm khi đứng yên, 1,2 cm khi đang gõ số.

### 7.6. Đo ngược (`measureGirth`)

Bắn 180 tia từ trục thân, tìm điểm ra khỏi bề mặt bằng bước 0,5 cm rồi **chia đôi** 30 lần, nối thành đa giác và tính chu vi. Trang hiển thị số đo này, test dùng nó để kiểm tra sai số.

---

## 8. Dựng áo

### 8.1. Mô hình danh định (`buildGarmentModel`)

Sáu mặt cắt theo đúng bảng size: cổ, vai, nách, ngực, eo, gấu (số mũ 2,6 cho vai đến gấu; tỉ lệ sâu 0,70–0,82). Gấu nằm ở y = −chiều dài áo.

### 8.2. Mặc lên người (`buildGarmentDisplay`)

1. **Lấy mẫu độ cao** mỗi 1,2 cm, nội suy PCHIP, tính áp lực.
2. **Rủ vải:** phần áo dư (tối đa 2,15 cm) được uốn thành nếp bằng tổng các hàm cos/sin theo góc và độ cao, tăng dần từ nách xuống, có nếp chéo quanh nách. Đây là hiệu ứng hình ảnh, **không mô phỏng vật lý vải**.
3. **Đẩy ra ngoài thân** (`pushOut`): đi dọc tia cho đến khi trường khoảng cách đạt khe hở 0,3 cm. Chỉ ảnh hưởng hiển thị, không đổi áp lực hay kích thước danh định.
4. **Lan tiếp xúc:** quanh điểm áo chạm người, các điểm lân cận được nâng theo độ suy giảm bậc hai (tối đa 1,65 cm), giống vải dệt căng qua chỗ lõm.
5. **Bắc ngang ngực** (dáng nữ khi có ảnh): mặt trước phủ phẳng giữa hai đỉnh ngực.
6. **Đường cổ:** phía trước khoét thấp hơn phía sau.

### 8.3. Chi tiết

| Bộ phận | Cách dựng |
|---|---|
| Cổ tròn | 6 vòng tạo gân cổ cuộn |
| Cổ polo | Chân cổ đứng + lưới cổ bẻ mở trước, đầu lá cổ tựa đúng lên bề mặt áo |
| Gấu, cửa tay | Vòng gập vào trong (`HEM_FOLD`) |
| Tay áo | 5 vòng chỏm vai luồn từ trong thân ra, rồi ống chạy dọc trục tay; vòng nách ≈ ngực × 0,36 / 2π |
| Tay dài | Thuôn dần về cổ tay; chiều dài dư dồn thành nếp chun ở cổ tay |

Các vòng được nối thành ống tam giác (`ringsToGeometry`), rồi gộp thân, tay, cổ bằng `mergeGeometries`. Màu chật ghi vào **màu đỉnh** (vertex color).

---

## 9. Phủ ảnh lên áo

### 9.1. Căn ảnh vào lưới (`registerPhoto`)

Chiếu phẳng đơn giản sẽ lệch, vì dáng áo 3D không trùng dáng áo trong ảnh. Nên mỗi ảnh được căn **theo từng hàng**:

1. Chiếu các đỉnh lên trục ngang của góc chụp.
2. Quét cạnh các tam giác để lấy mép trái, mép phải của áo 3D trên 128 hàng (cùng cách chia với ảnh).
3. **Khớp cửa tay:** nếu cả lưới và ảnh đều có `cuffRow`, co giãn chiều dọc tuyến tính từng đoạn để hai cửa tay trùng nhau.
4. **Khớp ngang:** vị trí tương đối giữa hai mép của lưới được ánh xạ sang hai mép trong ảnh.
5. **Giữ tỉ lệ ở giữa:** càng gần trục giữa càng dùng phép chiếu tuyến tính, để hàng nút và cổ không bị méo.
6. **Neo cửa tay** (ảnh trước và sau): cả vòng cửa tay bám vào gấu tay trong ảnh, nên sọc viền hẹp vẫn còn khi đổi size.

Góc 45° được tính thêm một bộ UV lật cho phía bên trái.

### 9.2. Shader trộn ảnh (`createPhotoMaterial`)

Sửa `MeshStandardMaterial` qua `onBeforeCompile`, nên áo vẫn có ánh sáng PBR (roughness 0,85).

- Hướng bề mặt = 78% pháp tuyến + 22% hướng tỏa từ trục.
- Trọng số mỗi ảnh = `pow(max(độ hướng về góc chụp, 0), 9)`: ảnh chụp gần chính diện mảng đó chiếm ưu thế.
- Vùng giữa thân trước và thân sau dành riêng cho ảnh thẳng (`smoothstep`), tránh chi tiết bị vẽ hai lần.
- Vùng cổ lấy từ ảnh mặt trước; vùng cửa tay chuyển tiếp giữa ảnh trước và sau.
- **Cân sáng:** mỗi ảnh nhân hệ số `√(độ sáng ảnh trước / độ sáng ảnh đó)`, giới hạn 0,8–1,25.
- Chỗ không ảnh nào phủ thì ngả dần về màu trung bình của áo, nên thiếu ảnh sau cũng không bị in hình mặt trước ra lưng.
- Độ đỏ vùng chật được giải mã từ màu đỉnh và trộn lên trên ảnh.

Màu của một điểm áo không đổi khi xoay camera; chỉ phối cảnh và ánh sáng thay đổi.

---

## 10. Hiển thị

- **Một canvas, năm khung nhìn:** một `Canvas` cố định phủ toàn cửa sổ, `View.Port` vẽ khung chính và 4 khung nhỏ (0°, 45°, 90°, 180°). Chỉ cần một WebGL context, các khung dùng chung lưới.
- **Camera:** FOV 32°, cách 2,1 m, nhìn vào điểm (0; −0,33; 0). `OrbitControls` cho xoay, zoom 1,1–3,4 m, không kéo ngang. Bấm khung nhỏ đưa khung chính về góc đó.
- **Ánh sáng:** ambient 0,8 và hai đèn hướng 1,6; 0,7.
- **Shader ma-nơ-canh** (`Mannequin.tsx`): nhựa trắng bóng, gồm diffuse bọc (wrapped diffuse), specular theo half-vector, viền fresnel.
- **Chế độ trong suốt:** vẽ 2 lượt (lượt đầu chỉ ghi độ sâu) để mặt sau không hiện thành lớp thứ hai.
- **Hiệu năng:** `ssr: false` (WebGL chỉ có ở trình duyệt), `useDeferredValue` khi gõ, lưới thô rồi mịn, `dpr` [1, 2], giải phóng geometry, material, texture cũ.
- **Dự phòng:** trình duyệt không có WebGL thì hiện thông báo; ảnh lỗi thì áo hiện màu vải trơn.

---

## 11. Danh sách thuật toán và kỹ thuật

| # | Thuật toán / kỹ thuật | Giải quyết việc gì | Nơi cài đặt |
|---|---|---|---|
| 1 | Phân tích bảng size, chuẩn hóa đơn vị | Dữ liệu sản phẩm không đồng nhất | `productFit.ts` |
| 2 | Ước lượng màu nền từ viền ảnh | Biết nền màu gì | `garmentPhotos.borderColor` |
| 3 | Flood fill từ viền | Tách áo khỏi nền | `garmentMask` |
| 4 | Vá khe theo hàng và cột | Không mất viền áo màu sáng | `garmentMask` |
| 5 | Erosion hình thái | Bỏ viền răng cưa | `erodeMask` |
| 6 | Hộp bao, tỉ lệ, đối xứng gương | Đoán góc chụp | `maskBBox`, `mirrorSymmetry`, `classifyViews` |
| 7 | Loang màu (dilation theo màu) | Không lấy nhầm màu nền | `bleedBackground` |
| 8 | Quét đường viền 128 hàng | Mô tả hình dạng áo trong ảnh | `tracePhotoRows` |
| 9 | Heuristic hình dạng | Tay dài/ngắn, phom, cổ, áo lửng | `detectFrontSleeve`, `measureFrontCut`, `hasRaisedCollar` |
| 10 | Siêu elip + giải chu vi công thức đóng | Mặt cắt đúng số đo | `ellipse.ts` |
| 11 | Spline đơn điệu PCHIP | Nối mặt cắt trơn, không vọt | `ringInterpolation.ts` |
| 12 | Hàm Gauss tạo khối | Ngực, lưng, độ cong thân | `bodyGeometry.ts` |
| 13 | Trường khoảng cách có dấu (SDF) | Mô tả cả ma-nơ-canh bằng một hàm | `bodyField.ts` |
| 14 | Smooth-min / smooth-max đa thức | Ghép khối mềm, bo mép | `smin` |
| 15 | Naive Surface Nets + loại khối xa | SDF → lưới tam giác | `surfaceNets.ts` |
| 16 | Gỡ mặt mơ hồ | Lưới manifold, không lật mặt | `resolveAmbiguousFaces` |
| 17 | Chiếu Newton, pháp tuyến từ gradient | Bề mặt chính xác, bóng trơn | `surfaceNets.ts` |
| 18 | Bắn tia + chia đôi | Đo vòng trên lưới | `measureGirth` |
| 19 | Ray marching đẩy ra khỏi mặt | Áo không xuyên người | `pushOut` |
| 20 | Áp lực = bán kính thân − áo | Đo độ vừa | `buildGarmentDisplay` |
| 21 | Biến dạng theo hàm lượng giác, lan tiếp xúc | Nếp vải trông tự nhiên | `buildGarmentDisplay` |
| 22 | Nối vòng thành ống, gộp lưới | Dựng tay, thân, cổ | `ringsToGeometry`, `mergeGeometries` |
| 23 | Làm mờ 3×3 màu đỉnh | Tô đỏ chuyển mượt | `pressureColors` |
| 24 | Đăng ký đường viền theo hàng (UV) | Ảnh khớp vào dáng áo 3D | `registerPhoto` |
| 25 | Trộn ảnh theo hướng pháp tuyến | Ghép 4 ảnh không đường nối rõ | `photoMaterial.ts` |
| 26 | Cân sáng theo luma | Các ảnh cùng độ sáng | `createPhotoMaterial` |
| 27 | Depth pre-pass | Trong suốt đúng | `Mannequin.tsx` |

## 12. Kiểm thử, cách chạy, giới hạn

### Kiểm thử

```powershell
cd frontend
pnpm vitest run tests/demo-upper
```

9 file, 244 test (chạy ngày 2026-12-23, tất cả đạt): `bodyGeometry`, `ellipse`, `garmentGeometry`, `garmentPhotos`, `productFit`, `measurementValidation`, `fitHints`, `abuse-3d` (đầu vào xấu ở tầng hình học), `ui-3d-abuse` (ở tầng giao diện). Nội dung kiểm tra gồm lưới kín và manifold, chiều mặt, không NaN, áo không xuyên người, size nhỏ vẫn giữ kích thước.

### Chạy thử

Cách bật dịch vụ: [CHAY_DU_AN.md](CHAY_DU_AN.md). Mở `http://localhost:3000/store/try-on-3d` để thử áo mẫu, hoặc bấm "3D fit check" ở trang một sản phẩm áo.

### Giới hạn

- Là **bản xem trước trực quan**, không phải công cụ đo size chính xác.
- Cơ thể suy từ 4 số đo và tỉ lệ giả định; dáng người khác tỉ lệ đó sẽ lệch.
- Chỉ thân trên; ma-nơ-canh kết thúc ở hông trên.
- Không mô phỏng vải: không co giãn, trọng lực hay va chạm vật lý.
- Ảnh sản phẩm cần nền trơn, chụp phẳng, không có người. Áo cùng màu nền dễ tách sai.
- Đoán góc chụp và kiểu dáng là heuristic, có thể sai với ảnh lạ.
- Chi tiết ở đường may, hông áo và cửa tay chỉ gần đúng.
- Mượn ảnh màu khác thì hiển thị màu của ảnh đó, không phải màu đang chọn.
