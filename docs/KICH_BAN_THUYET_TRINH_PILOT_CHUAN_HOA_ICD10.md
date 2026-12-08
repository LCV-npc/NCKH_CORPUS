# Kịch bản thuyết trình: Pilot chuẩn hóa tên bệnh về concept ICD-10

**Thời lượng gợi ý:** 15–18 phút trình bày, 5–7 phút hỏi đáp. **Đối tượng:** giảng viên hướng dẫn và hội đồng ngành Khoa học Máy tính. Đây là lời thoại để tập nói; các số liệu dưới đây lấy từ báo cáo pilot chạy trên snapshot `2026.11.14-cv2`. Nếu chạy lại trên dữ liệu khác, cập nhật bảng số liệu và ví dụ trước khi thuyết trình.

## Slide 1 — Tiêu đề (45 giây)

**Trên slide:** “Chuẩn hóa cách gọi bệnh tiếng Việt về concept ICD-10 bằng từ điển có kiểm soát và weak supervision”. Sơ đồ một dòng: `câu → span bệnh → tối đa 3 concept gợi ý`.

**Lời nói:** “Em xin trình bày pilot chuẩn hóa tên bệnh trong văn bản y khoa tiếng Việt. Hệ thống hiện có NER để đánh dấu cụm bệnh. Vấn đề tiếp theo là: cụm bệnh trong bài báo hoặc hồ sơ có thể khác tên chính thức trong danh mục ICD-10. Vì vậy, em xây dựng bước tìm và xếp hạng các concept phù hợp. Pilot này chỉ đưa ra gợi ý để xem xét, chưa tự xác nhận mã bệnh.”

**Chuyển ý:** “Trước hết, em mô tả cụ thể sự khác nhau giữa bề mặt văn bản và tên trong danh mục.”

## Slide 2 — Bài toán và ví dụ (1 phút)

**Trên slide:** Ba cột: văn bản, tên chuẩn, concept. Ví dụ `tăng huyết áp → Bệnh lý tăng huyết áp → ICD10:I10:base`; `rối loạn sự thích ứng → các rối loạn sự thích ứng → ICD10:F432:base`. Ghi “ví dụ ánh xạ trong dữ liệu; không phải chẩn đoán tự động”.

**Lời nói:** “Nếu chỉ so sánh chuỗi bằng nhau tuyệt đối, hai cách viết trên có thể không trùng. Một số khác biệt chỉ là tiền tố ngữ pháp như ‘các’ hoặc ‘bệnh lý’. Một số trường hợp là tên viết tắt, tên thường dùng hoặc cách gọi trong ngữ cảnh. Mục tiêu của em là giữ một concept ID ổn định, đồng thời nhận ra nhiều cách biểu đạt khác nhau của concept đó. Khi văn bản có ‘tăng huyết áp’, kết quả cần đưa về concept I10 đã có trong từ điển, kèm nguồn để kiểm tra.”

## Slide 3 — Câu hỏi nghiên cứu và phạm vi (1 phút)

**Trên slide:** “Câu hỏi: khi đã biết span bệnh và câu chứa nó, cách nào tìm đúng concept ICD-10?”; ba giới hạn: không huấn luyện NER mới, không tự áp mã, chưa có nhãn chuyên gia.

**Lời nói:** “Em tách hai nhiệm vụ. NER tìm vị trí cụm bệnh trong câu; pilot này nhận cụm đó làm đầu vào và tìm concept. Ví dụ đầu vào gồm `mention = tăng huyết áp` và `sentence = Người bệnh có tăng huyết áp`. Đầu ra là danh sách tối đa ba concept được xếp hạng. Vì chưa có người rà soát nhãn, em gọi dữ liệu huấn luyện và đánh giá là silver, nghĩa là nhãn do quy tắc hoặc từ điển sinh ra, chưa phải gold được chuyên gia xác nhận. Kết luận nghiên cứu vì thế giới hạn ở phép thử kỹ thuật.”

## Slide 4 — Nguồn dữ liệu và cấu trúc concept (1 phút)

**Trên slide:** Crosswalk `concept_hierarchy_crosswalk_v1.json`, ICD-10 `icd10_v1.json`, corpus `train/dev/test.jsonl`. Liệt kê trường `concept_id`, `canonical_term`, `name_en`, `provenance`, `surface_form`, `match_method`.

**Lời nói:** “Từ điển gốc cung cấp mã ICD-10 và tên chuẩn tiếng Việt. Crosswalk lưu concept, tên tiếng Anh và nguồn từ tệp Excel. Trong cùng crosswalk có controlled vocabulary, tức những cách viết đã được quy tắc cho phép và gắn lại concept ID. Em chỉ dùng các entry đang hoạt động, không mơ hồ, có nguồn truy xuất. Tên tiếng Anh là thông tin hiển thị và kiểm tra, không tự dịch văn bản tiếng Việt bằng máy. Corpus hiện có 709 tóm tắt bài báo và 705 thực thể thuộc nhiều nhãn; trong pilot này em chỉ lọc các mention bệnh có concept ICD-10.”

## Slide 5 — Luồng xử lý khi chạy hệ thống (1 phút)

**Trên slide:** Sơ đồ `Văn bản → NER/span → câu chứa span → exact/controlled? → nếu chưa chắc: retrieve 30 → rank → tối đa 3 gợi ý`.

**Lời nói:** “Bước đầu NER hoặc người dùng chỉ ra span bệnh và câu chứa span. Bộ chuẩn hóa kiểm tra xem span có một mapping exact hoặc controlled duy nhất không. Trường hợp chắc chắn đó vẫn đi theo cơ chế từ điển hiện hành. Chỉ khi chưa khớp hoặc có nhiều ứng viên, bộ tìm kiếm mới lấy các ứng viên gần nhất rồi xếp hạng. Giao diện API trả tối đa ba ứng viên cùng mã concept, tên chuẩn, tên tiếng Anh, điểm xếp hạng và nguồn. Trường `auto_applied` luôn là false, trạng thái là `SUGGESTION/UNCERTAIN`.”

## Slide 6 — Tạo nhãn weak và âm khó (1 phút 15 giây)

**Trên slide:** Cặp dương `(span, câu, concept_id)`; tối đa 5 âm gần nhất từ các concept khác; loại fuzzy; không dùng span sai offset.

**Lời nói:** “Mỗi thực thể bệnh trong corpus tạo một cặp dương: bề mặt được đánh dấu, câu chứa nó, và concept ID mà từ điển đã gán. Em kiểm tra offset để bảo đảm đoạn text trích ra đúng bằng span. Các fuzzy candidate bị loại khỏi nhãn dương, vì fuzzy chỉ là đề xuất chưa được xác thực. Với mỗi cặp dương, em lấy tối đa năm concept âm có bề mặt tương tự nhất. Âm khó hữu ích hơn âm chọn hoàn toàn ngẫu nhiên, vì mô hình phải phân biệt các bệnh có tên gần nhau. Tuy nhiên, toàn bộ các nhãn này vẫn là silver.”

## Slide 7 — Bốn phương pháp so sánh (1 phút 30 giây)

**Trên slide:** Bảng 4 hàng: exact/controlled; ký tự trigram; embedding ngữ nghĩa; weak ranker. Cột “đã chạy?” ghi ba hàng đầu/ cuối tương ứng: exact, ký tự, ranker đã chạy; embedding chưa chạy vì chưa có mô hình local.

**Lời nói:** “Baseline thứ nhất là tra cứu bề mặt exact hoặc controlled. Thứ hai, em biến mỗi tên thành tập trigram ký tự và tính cosine similarity, giúp tìm cách viết gần nhau. Thứ ba là nhánh embedding ngữ nghĩa bằng mô hình sentence-transformers có sẵn trên máy; nhánh này đã được lập trình, nhưng môi trường chạy hiện tại chưa có mô hình local, nên em không báo điểm cho nó. Thứ tư là ranker học từ cặp silver dương/âm. Điểm của ranker chỉ dùng để sắp thứ tự, không được hiểu là xác suất đúng mã bệnh.”

## Slide 8 — Đặc trưng và huấn luyện ranker (1 phút)

**Trên slide:** Bốn đặc trưng: cosine trigram, Jaccard token, tỷ lệ độ dài token, token ngữ cảnh trùng tên ứng viên. Một dòng “pairwise logistic, tối đa 5 âm/dương”.

**Lời nói:** “Ranker nhận hai ứng viên cho cùng một mention và học sao cho concept silver dương có điểm cao hơn âm khó. Em dùng bốn đặc trưng dễ giải thích: độ giống ký tự, lượng từ chung, độ dài tương đối, và những từ ở ngoài mention nhưng nằm trong câu. Đây là mô hình nhỏ để thử xem ngữ cảnh và tín hiệu kết hợp có giúp hơn chỉ dùng độ giống chuỗi không. Em không hiệu chỉnh điểm thành xác suất lâm sàng.”

## Slide 9 — Thiết kế đánh giá tránh rò rỉ (1 phút 30 giây)

**Trên slide:** `train / dev / test` theo `article_id`; 5 surface form giữ lại; bỏ khỏi train và alias index; dev chọn mô hình, test báo cáo.

**Lời nói:** “Nếu để cùng một cách viết trong cả train và test, điểm cao chỉ có thể phản ánh việc nhớ tên đã có. Do đó, em dùng split bài báo có sẵn và chọn năm surface form trong test mà concept vẫn còn ít nhất một tên khác trong từ điển. Em bỏ những surface form này khỏi train và khỏi chỉ mục tra cứu của thử nghiệm. Dev giữ lại được dùng để chọn phương pháp; test giữ lại chỉ báo cáo sau khi đã chọn. Điều kiện có tên khác là cần thiết: nếu bỏ tên duy nhất của concept khỏi từ điển, không phương pháp nào dựa trên từ điển có thể truy hồi concept đó. Thiết kế này có ích cho pilot nhưng quy mô vẫn nhỏ.”

## Slide 10 — Chỉ số và cách đọc (1 phút)

**Trên slide:** `Recall@1`, `Recall@3`, `MRR`, `coverage`. Định nghĩa ngắn: đúng vị trí 1; đúng trong 3; trung bình nghịch đảo thứ hạng; concept đúng có trong 30 ứng viên.

**Lời nói:** “Recall@1 đo tỷ lệ concept silver đúng đứng đầu. Recall@3 đo tỷ lệ concept đó nằm trong ba gợi ý. MRR xem concept đúng xuất hiện sớm tới đâu trong danh sách. Coverage đo tỷ lệ concept đúng được bộ tìm ứng viên đưa vào tối đa 30 concept ban đầu. Nếu coverage thấp, cải thiện ranker không giải quyết được vì đáp án không có trong danh sách. Các chỉ số này đo sự phù hợp với nhãn silver, chưa đo độ đúng lâm sàng.”

## Slide 11 — Kết quả trên dev giữ lại (1 phút 15 giây)

**Trên slide:** `n=12`. Exact Recall@1/3 = 0/0; ký tự = 0,2500/0,8333; weak ranker = 0,2500/0,4167.

**Lời nói:** “Trên 12 mention dev có bề mặt bị giữ lại, baseline exact không thể khớp vì bề mặt đã được bỏ khỏi index theo chủ đích. Phương pháp ký tự đạt Recall@1 bằng 0,25 và Recall@3 bằng 0,8333. Ranker weak có Recall@1 cũng là 0,25 nhưng Recall@3 giảm còn 0,4167. Tiêu chí em đặt trước là chỉ chọn ranker khi Recall@1 tăng và Recall@3 không giảm. Vì vậy ranker không được chọn cho API trong snapshot này.”

## Slide 12 — Kết quả trên test giữ lại (1 phút 15 giây)

**Trên slide:** `n=17`. Ký tự Recall@1 = 0,4118, Recall@3 = 0,9412, MRR = 0,6029, coverage = 1,0. Weak ranker Recall@1 = 0,4706, Recall@3 = 0,6471, MRR = 0,6471, coverage = 1,0.

**Lời nói:** “Trên test giữ lại, ranker có Recall@1 nhỉnh hơn phương pháp ký tự, nhưng Recall@3 thấp hơn đáng kể. Điều này không thay đổi quyết định chọn mô hình vì test không được dùng để chọn lại. Với mục tiêu trả tối đa ba gợi ý, Recall@3 là một chỉ số thực dụng; ở đây phương pháp ký tự phù hợp hơn. Coverage bằng một trên 17 mention cho thấy concept silver có trong 30 ứng viên; vấn đề còn lại nằm ở xếp hạng. Số lượng 17 nhỏ, nên không suy rộng thành kết luận cho toàn bộ bệnh ICD-10.”

## Slide 13 — Minh họa API (1 phút 15 giây)

**Trên slide:** Request JSON `{"mention":"tăng huyết áp","sentence":"Người bệnh có tăng huyết áp."}`. Hai khả năng: exact trả `DETERMINISTIC_MAPPING_AVAILABLE`; cách gọi chưa chắc trả `SUGGESTION/UNCERTAIN`, tối đa 3 ứng viên.

**Lời nói:** “Em tích hợp một endpoint riêng `/api/normalize-icd10`. Đầu vào gồm mention và câu. Khi từ điển đã có một mapping duy nhất, API trả trạng thái cho biết có mapping xác định để luồng NER hiện tại xử lý. Khi chưa chắc, API trả danh sách gợi ý. Hai endpoint NER hiện có cũng trả thêm `icd10_suggestions` cho các prompt bệnh chưa chắc chắn mà NER đã phát hiện. Mỗi gợi ý có concept ID, tên chuẩn, tên tiếng Anh nếu có, bề mặt khớp, phương pháp, nguồn và điểm. Không có thao tác tự ghi mã vào hồ sơ, không tự sửa từ điển. Mô hình weak chỉ có thể được nạp nếu báo cáo đánh giá chọn nó và phiên bản crosswalk khớp.”

## Slide 14 — Giới hạn khoa học (1 phút 15 giây)

**Trên slide:** Silver ≠ gold; 5 form và 17 mention test; corpus chủ yếu là trường hợp từ điển từng khớp; embedding chưa chạy; không đánh giá end-to-end NER + chuẩn hóa.

**Lời nói:** “Em nhấn mạnh bốn giới hạn. Thứ nhất, nhãn do từ điển sinh nên mô hình có thể học lại thiên lệch của từ điển. Thứ hai, tập kiểm tra chỉ có năm cách viết giữ lại và 17 mention test, chưa đủ đại diện cho tất cả chuyên khoa hay bệnh hiếm. Thứ ba, dữ liệu chủ yếu chứa trường hợp hệ thống từng khớp; nó chưa chứng minh nhận biết đúng các cách gọi hoàn toàn mới. Thứ tư, nhánh embedding chưa có số liệu vì môi trường hiện tại chưa có mô hình local. Benchmark NER công khai nếu dùng chỉ đánh giá bước tìm span, không tự tạo gold cho ánh xạ ICD-10.”

## Slide 15 — Hướng phát triển và kết luận (1 phút)

**Trên slide:** Ba bước: thu thập unmatched mentions; chuyên gia rà soát độc lập; so sánh lại trên gold và theo chuyên khoa. Một dòng kết luận: “Giữ từ điển và gợi ý review; chưa tự áp mã.”

**Lời nói:** “Giai đoạn tiếp theo là lấy những mention thật mà từ điển hiện tại bỏ sót, bảo đảm đa dạng chuyên khoa và loại biến thể. Sau đó cần người có chuyên môn y tế xác nhận cả span lẫn concept ID, đồng thời ghi trường hợp không đủ thông tin để mã hóa. Khi có gold, em sẽ đánh giá lại retrieval, ranker, sai mã và khả năng khái quát theo bài báo và chuyên khoa. Kết luận của pilot hiện tại là phương pháp ký tự tạo gợi ý tốt hơn trong ba vị trí đầu trên tập dev giữ lại; ranker weak chưa được triển khai. Hệ thống chỉ gợi ý để người dùng xem xét.”

## Phần demo nếu hội đồng yêu cầu (2 phút)

1. Mở `docs/ICD10_NORMALIZATION_PILOT.md`, chỉ vào lệnh chạy và báo cáo `text/icd10_normalization_pilot.json` tại máy thử nghiệm.
2. Gửi một mention exact/controlled. Giải thích vì sao endpoint báo mapping chắc chắn thay vì chạy AI.
3. Gửi một cách viết không exact nhưng vẫn có tên gần trong từ điển. Chỉ ra tối đa ba ứng viên, điểm xếp hạng không phải xác suất, `auto_applied=false`.
4. Mở `model_selection.selected=character` trong báo cáo. Nhấn mạnh đây là quyết định theo dev, không chọn theo test.

## Câu hỏi thường gặp và câu trả lời ngắn

**“Tại sao không lấy luôn tên ICD-10 để tìm trong văn bản?”** — Vì tên chính thức có tiền tố, kiểu diễn đạt và mức chi tiết khác cách viết trong bài báo. Dùng exact làm baseline, rồi thêm gợi ý khi exact không khớp.

**“Silver khác gold thế nào?”** — Silver là nhãn tạo bằng quy tắc/từ điển, có thể sai hoặc thiếu. Gold cần người có chuyên môn xác nhận độc lập theo hướng dẫn gán nhãn.

**“Tại sao ranker có điểm test Recall@1 cao hơn mà không dùng?”** — Tiêu chí chọn dựa trên dev đặt trước: Recall@1 phải tăng và Recall@3 không giảm. Ranker không đạt trên dev. Chọn lại theo test sẽ gây thiên lệch đánh giá.

**“Embedding đã được so sánh chưa?”** — Nhánh code đã có nhưng chưa chạy vì chưa có mô hình local. Báo cáo ghi `not_available`; em không gán số liệu giả.

**“Số 0 ở baseline exact trên test có nghĩa từ điển kém?”** — Không. Đây là phép thử cố ý bỏ năm surface form khỏi index để đo khả năng truy hồi khi gặp cách viết chưa có. Trên dữ liệu thường, exact vẫn hoạt động theo từ điển hiện hành.

**“Có thể tự áp mã cho hồ sơ xuất viện không?”** — Chưa. Pilot chỉ trả gợi ý chưa chắc chắn. Cần dữ liệu gold và đánh giá sai mã có tác động lâm sàng trước khi xem xét tự động hóa.

**“Mô hình có giải quyết tên bệnh hoàn toàn mới không?”** — Chưa thể khẳng định. Nó chỉ xếp hạng concept đang có trong từ điển. Nếu bệnh hoặc cách gọi chưa có tín hiệu đủ mạnh trong chỉ mục, hệ thống có thể gợi ý sai hoặc không gợi ý.

**“Làm sao tái lập?”** — Lưu phiên bản từ điển, SHA-256 crosswalk và manifest, seed, split theo bài báo, tập surface form giữ lại, mã chạy và báo cáo JSON. Script và lệnh chạy được ghi trong tài liệu pilot.
