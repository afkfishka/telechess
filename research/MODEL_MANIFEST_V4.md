# Контрольные суммы локальных GGUF и исполняемых файлов

Сгенерировано **из реальных байтов на Windows-ПК**, без повторения inference. Промпты и ответы не изменялись. Обязательные лицензионные условия для распространения конвертированных GGUF проверяются **отдельно**; SHA256 не является подтверждением лицензии.

| Файл | Статус использования | Размер, байт | SHA256 |
| --- | --- | ---: | --- |
| android-benchmark/models/google_gemma-4-E2B-it-Q4_K_M.gguf | v4: RTX100, A55-60 | 3462680032 | 923c4c86177d2ee173a7f5b4fa3d0ac65f5962ab15e6d6a5bc250aec4fd7bf7e |
| android-benchmark/models/mistralai_Ministral-3-3B-Instruct-2512-Q4_K_M.gguf | v4: RTX100, A55-partial | 2146498528 | fec9d28c7f8dab7c6857d54b56c8264cce57d6f6d9003bd4110f6457f071c65a |
| android-benchmark/models/Qwen3.5-2B-Q4_K_M.gguf | v4: RTX100, A55-60 | 1396198496 | 57a1085840f497d764a7fc5d346922dbde961efb54cc792ea81d694fd846a1d8 |
| android-benchmark/models/Qwen_Qwen3.5-4B-Q4_K_M.gguf | v4: RTX100, A55 | 3013027808 | 13c16f426047e2de38cd075bdade4a7bcbc8c774384876f677740cda65f8a983 |
| pc-benchmark/models/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf | v4: RTX100, A55-partial | 2497280736 | 2fde00ce69dd4899c70d020845e2638353015bba0fdf161b3eb965f2bca4464e |
| pc-benchmark/models/Qwen_Qwen3.5-4B-Q3_K_M.gguf | v4: RTX100 | 2575656928 | 049c71be191fb980a2851ee4d141f437feb50f001191e9b51bd4f6ab2b04146a |
| pc-benchmark/models/Qwen_Qwen3.5-4B-Q5_K_M.gguf | v4: RTX100 | 3443763168 | 21c4643259ce62ffd979848e5819ce03823fd9e9902279ab54cc0d572d83d33e |
| android-benchmark/models/LFM3-1.7B-Q4_K_M.gguf | v4: RTX100, base not instruct | 1099627808 | 3793e1e6e2266919d6e015287221b41100175a98eddaba92e111aed3b05c93c4 |
| android-benchmark/models/Qwen3.5-0.8B-Q4_K_M.gguf | historical v3 only | 579615840 | fb044e93939a70469c905781334f5de1e6c8b608ced6cbc8c9249bd4127d9526 |
| android-benchmark/models/LFM2.5-1.2B-Instruct-Q4_K_M.gguf | historical v3 only | 730895168 | b1b3de114215d9507409a662a501a631095a479a419584e8a2ded6304b19b4f5 |
| android-benchmark/engine/runtime/llama-server | llama.cpp engine b13146 | 7192 | db82377125f69e87c06b402bba1af072e2a4c4cc9945946e4d6378cc213a84d7 |
| pc-benchmark/engine/cuda/llama-server.exe | llama.cpp engine b13146 | 10240 | 122d8cb015bf735ab2e6b620209a3f1f154a123b52ba615ecfe4b20fa950c15b |
| pc-benchmark/engine/cpu/llama-server.exe | llama.cpp engine b13146 | 10240 | 122d8cb015bf735ab2e6b620209a3f1f154a123b52ba615ecfe4b20fa950c15b |

После переустановки любого бинарника или изменения GGUF пересчитать этот манифест перед сравнением с более ранними метриками. При расходящихся хешах считать модели **разными артефактами**, даже если в имени совпадают архитектура и квантизация. Исполняемые бинарники Android CPU и Windows CUDA отличаются; Vulkan/NPU из этих контрольных сумм не следует.
