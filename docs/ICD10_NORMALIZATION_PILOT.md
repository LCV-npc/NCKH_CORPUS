# Pilot chuẩn hóa concept ICD-10 từ cụm bệnh và câu chứa cụm bệnh

## Phạm vi

Đầu vào là span bệnh đã được NER hoặc người dùng chỉ ra cùng câu chứa span. Pilot chỉ chuẩn hóa concept. Nó không đánh giá khả năng phát hiện span và không xác nhận chẩn đoán. Dữ liệu từ `text/corpus` là `PROVISIONAL`; toàn bộ nhãn sử dụng để train và đánh giá là **silver**.

## Dữ liệu và truy xuất nguồn

- Tên chuẩn, mã, tên tiếng Anh, nguồn Excel: `backend/core/Tu Dien Y Hoc/concept_hierarchy_crosswalk_v1.json`.
- Biến thể có kiểm soát: `controlled_vocabulary.entries` trong cùng crosswalk; chỉ lấy `ACTIVE`, `active_for_ner`, `ambiguous=false`.
- Alias ICD-10 hoạt động: `backend/core/Tu Dien Y Hoc/icd10_v1.json`.
- Corpus: `text/corpus/{train,dev,test}.jsonl`, split theo bài báo; mỗi hàng silver giữ `article_id`, mention, câu, `concept_id`, phương thức khớp, nguồn và phiên bản từ điển. Fuzzy không được dùng làm nhãn đúng.
- Báo cáo ghi SHA-256 của crosswalk và manifest. Nên lưu bản báo cáo cùng snapshot dữ liệu để tái lập.

## Chạy thí nghiệm

Từ thư mục `backend`:

```powershell
..\.venv\Scripts\python.exe -m scripts.run_icd10_normalization_pilot --corpus ..\text\corpus --output ..\text\icd10_normalization_pilot.json
```

Bốn nhánh so sánh được cài đặt: tra cứu exact/controlled, độ giống ký tự trigram, embedding ngữ nghĩa và ranker học từ cặp silver dương/âm khó. Nhánh embedding cần một mô hình `sentence-transformers` có sẵn trên máy; chạy với `--embedding-model <đường_dẫn_mô_hình_local>`. Nếu chưa có mô hình, báo cáo ghi `not_available`, không suy diễn điểm số. Cài `sentence-transformers` trong môi trường thử nghiệm khi sử dụng nhánh này.

Chia tập theo `article_id` từ corpus. Trên tập test, chọn những surface form có ít nhất một tên khác của cùng concept trong từ điển. Loại toàn bộ các form này khỏi tập train, khỏi chỉ mục tra cứu trong thử nghiệm, và khỏi dev thông thường. `dev_heldout` chọn phương pháp triển khai; `test_heldout` chỉ báo cáo. Việc giữ lại 5 form làm đánh giá nhỏ và chưa đại diện cho tất cả tên bệnh mới.

Ranker học bằng logistic pairwise trên 4 đặc trưng: độ giống ký tự, Jaccard token, tỷ lệ độ dài token, và token câu ngoài mention trùng với tên ứng viên. Mỗi nhãn dương lấy tối đa 5 ứng viên âm gần nhất. Điểm là điểm xếp hạng, **không phải xác suất**. Ranker chỉ được chọn nếu trên `dev_heldout` Recall@1 cao hơn phương pháp ký tự và Recall@3 không giảm. Test không tham gia lựa chọn.

Các chỉ số tính trên mention silver: Recall@1, Recall@3, MRR, coverage trong 30 ứng viên. Báo cáo giữ `n` và ví dụ. Các mention lặp trong cùng bài có thể làm chỉ số phụ thuộc nhau; cần đánh giá thêm theo bài và theo surface form khi corpus lớn hơn.

## Kết quả chạy trên snapshot hiện tại

Crosswalk phiên bản `2026.11.14-cv2`; corpus train/dev/test có lần lượt 522/69/75 mention bệnh. Sau khi giữ lại 5 surface form, train có 464 mention; `dev_heldout` 12 và `test_heldout` 17.

| Phương pháp | Dev giữ lại Recall@1 | Dev giữ lại Recall@3 | Test giữ lại Recall@1 | Test giữ lại Recall@3 | Test MRR | Test coverage |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exact/controlled | 0 | 0 | 0 | 0 | 0 | 0 |
| Ký tự trigram | 0,2500 | 0,8333 | 0,4118 | 0,9412 | 0,6029 | 1,0000 |
| Ranker weak | 0,2500 | 0,4167 | 0,4706 | 0,6471 | 0,6471 | 1,0000 |
| Embedding | Chưa chạy | Chưa chạy | Chưa chạy | Chưa chạy | Chưa chạy | Chưa chạy |

**Lựa chọn:** độ giống ký tự. Ranker weak chưa đạt tiêu chí trên dev giữ lại, dù Recall@1 trên test cao hơn. Không được dùng test để đổi quyết định sau khi xem kết quả.

## API tích hợp

`POST /api/normalize-icd10` (quyền admin) nhận:

```json
{"mention":"tăng huyết áp","sentence":"Người bệnh có tăng huyết áp."}
```

Nếu có đúng một mapping exact/controlled, API trả `DETERMINISTIC_MAPPING_AVAILABLE` và không chạy ranker. Nếu chưa có mapping chắc chắn hoặc có nhiều mapping, API trả tối đa 3 ứng viên với `concept_id`, tên chuẩn, tên tiếng Anh, bề mặt khớp, nguồn, phương pháp, điểm và `review_state=SUGGESTION/UNCERTAIN`. `auto_applied=false`. Kết quả không tự ghi mã vào hồ sơ hay cập nhật từ điển. Có thể cấu hình `NCKH_ICD10_PILOT_REPORT`; API chỉ nạp trọng số ranker nếu báo cáo chọn ranker trên dev và SHA-256 crosswalk trùng.

Hai endpoint NER hiện có `/api/ner` và `/api/highlight-text` cũng trả trường bổ sung `icd10_suggestions` cho tối đa 20 prompt bệnh chưa chắc chắn mà NER đã phát hiện. Các trường `entities` và `suggestions` cũ vẫn giữ nguyên. Nếu NER không phát hiện được span bệnh thì pilot không tự tạo span mới; cần bổ sung bước phát hiện mention ở một nghiên cứu riêng.

## Giới hạn và bước nghiên cứu tiếp

Corpus silver chủ yếu được tạo từ từ điển, nên phép thử kiểm tra khả năng tìm lại mapping đã có và biến thể giữ lại. Tập này không là gold lâm sàng. NER benchmark công khai chỉ dùng cho nhận diện span, không tạo gold cho ánh xạ ICD-10. Cần thu thập mention chưa có trong từ điển, phân tầng theo bệnh/chuyên khoa/loại cách gọi, rà soát độc lập bởi chuyên gia y tế, và đo sai mã nguy hiểm trước khi công bố độ chính xác lâm sàng hoặc tự áp mã.
