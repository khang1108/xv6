# Product Requirements — OS Viva

Status: Design baseline v1.0. Audience: learner and implementation agent.

## 1. Problem and goals

Người học cần chuẩn bị cho vấn đáp ba đồ án xv6, trong đó mỗi lab có một câu lý thuyết, một câu về vị trí/cách triển khai code, và một câu áp dụng vào tình huống phát sinh. Mục tiêu chính là hiểu, truy vết và giải thích được code của nhóm; không tối ưu cho một điểm số giả lập.

- Understand: nắm nguyên lý OS và cơ chế liên quan.
- Trace: mô tả execution flow, user/kernel interactions, process và memory behavior.
- Explain: biết code nằm ở đâu, code gốc và phần thay đổi, lý do thiết kế.
- Reason: dự đoán kết quả, xử lý edge cases, debugging và thay đổi giả thiết.

## 2. Scope

| Lab ID | Chủ đề | Bài tập (topic IDs) |
|---|---|---|
| lab01 | xv6 User Programs / File System | pingpong, primes, cp, tree, du, diff |
| lab02 | System Call | trace, sysinfo, ptree (bao gồm pstree) |
| lab03 | Page Table | ugetpid (USYSCALL), vmprint, pgaccess |

Căn cứ: CQ_Lab01.docx; Lab2_OS_System_Call.docx; Lab3_OS_PageTable.pdf; Hướng dẫn project 3 - PageTable.pdf. Nội dung triển khai phải xác định từ source và patch của từng lab, không lấy lời giải MIT thay cho code thật.

## 3. Ten MVP capabilities

| ID | Capability | Acceptance outcome |
|---|---|---|
| M01 | Import spec, source, patch của 3 lab | Mỗi lab có snapshot độc lập; báo lỗi/missing data rõ ràng |
| M02 | Phân biệt code baseline và code thay đổi | Viewer hiển thị diff, nguồn gốc verified/unknown, đúng version |
| M03 | Dynamic questions đa dạng | Sinh mới theo 3 category, 13 strategies, difficulty; không có bank soạn sẵn |
| M04 | Adaptive follow-up | Hỏi đúng gap hoặc thử thách mới, không mắc kẹt vô hạn |
| M05 | Progressive hints | 3 mức, không đưa lời giải đầy đủ ngay ở mức đầu |
| M06 | Explanation & source grounding | Feedback, câu trả lời mẫu và source refs hợp lệ |
| M07 | Code Viewer | Full source, focused code, diff; click reference mở đúng dòng |
| M08 | Workflow visualization | Flow/sequence/call graph sinh từ bằng chứng, render Mermaid |
| M09 | Learning history & mastery | Lưu local, phân biệt độc lập/có trợ giúp; ôn điểm yếu |
| M10 | Mock Viva | 9 câu chính: 3 lab × theory/implementation/scenario; review cuối phiên |

## 4. Primary experience

Practice là mặc định. Nếu đã cấu hình API và có lab sẵn sàng, nhấn Start Practice để AI tự chọn câu hỏi. Không bắt chọn model, topic, category hoặc difficulty mỗi phiên. Có bộ lọc tùy chọn (all labs / lab / topic; adaptive / coverage / random / workflow; auto/basic/intermediate/advanced).

Learning loop: sinh câu → tự trả lời → feedback ngắn → follow-up/hint nếu cần → xem giải thích, source, flow → lưu progress → câu tiếp theo. Người dùng có thể bỏ qua, chủ động hỏi sâu, xem lời giải hoặc dừng bất kỳ lúc nào. Không có giới hạn số câu trong adaptive practice.

Mock Viva là một biến thể luyện tập, không phải hệ thống thi chính thức. Chỉ bắt đầu khi cả ba lab có dữ liệu phù hợp. Backend lên kế hoạch 9 slot cố định, sinh câu theo nhu cầu, không hint hoặc lộ đáp án trong lúc làm. Có skip; câu skip được ghi nhận chưa trả lời, không tự chấm sai. Review sau cả 9 slot hoặc khi người dùng chủ động kết thúc sớm (đánh dấu incomplete). Có thể chuyển câu yếu thành lượt luyện mới.

Knowledge là nơi khám phá source/diff/spec và workflow, không phải một chatbot tổng quát. Progress gồm lịch sử và ma trận kỹ năng. Settings chỉ dùng khi cần đổi API hoặc quản lý lab.

## 5. Non-goals

Authentication, nhiều người dùng, leaderboard, chấm điểm học thuật, voice, chạy xv6 tự động, chỉnh sửa source, Question Bank thủ công, report ingestion, cloud sync, vector DB, multi-agent, Redis, message queue, microservices. Không yêu cầu Docker. Không tự thêm mục tiêu mới.

## 6. Success criteria

- Người học vào Practice và bắt đầu nhanh sau setup một lần.
- Các câu hỏi implementation đều gắn source thực tế; AI biết khi thiếu bằng chứng.
- Trải nghiệm nhiều kiểu suy luận, không chỉ định nghĩa hoặc lặp lại câu đã hỏi.
- Feedback giúp xác định gap, có gợi ý và giải thích dễ trình bày miệng.
- Source/diff/flow giúp nối hiểu biết từ dòng code đến toàn hệ thống.
- Reload hoặc lỗi provider không làm mất câu trả lời đã gửi; lịch sử và progress tồn tại qua restart.
- Mock Viva đáp ứng đúng cấu trúc 9 câu.

Các chỉ số mastery là ước lượng hỗ trợ học, không phải chứng nhận năng lực. Latency, chi phí và độ chính xác AI cần đo với provider và dữ liệu thật trước khi đặt mục tiêu định lượng.
