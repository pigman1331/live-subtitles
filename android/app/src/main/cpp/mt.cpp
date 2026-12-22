// 翻譯模型的最小 JNI 介面：載入、翻一句、釋放
#include <jni.h>
#include <string>
#include <vector>
#include "llama.h"

struct MT {
    llama_model * model = nullptr;
    llama_context * ctx = nullptr;
    llama_batch_ext * batch = nullptr;
    llama_sampler * smpl = nullptr;
    ~MT() {
        if (smpl) llama_sampler_free(smpl);
        if (batch) llama_batch_ext_free(batch);
        if (ctx) llama_free(ctx);
        if (model) llama_model_free(model);
    }
};

static bool feed(MT * m, const llama_token * t, int n, int pos0) {
    llama_batch_ext_clear(m->batch);
    for (int i = 0; i < n; i++) {
        const int idx = llama_batch_ext_add_token(m->batch, 0, t[i]);
        if (idx < 0) return false;
        const llama_pos p = pos0 + i;
        llama_batch_ext_set_pos(m->batch, idx, &p);
    }
    llama_batch_ext_set_output_logits(m->batch, n - 1, true);
    return llama_process(m->ctx, LLAMA_PROCESS_TYPE_DECODE, m->batch) == 0;
}

extern "C" JNIEXPORT jlong JNICALL
Java_tw_pigman_subs_Mt_load(JNIEnv * env, jobject, jstring path, jint threads) {
    llama_log_set([](ggml_log_level, const char *, void *) {}, nullptr);
    llama_backend_init();
    const char * p = env->GetStringUTFChars(path, nullptr);
    auto * m = new MT;
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    mp.load_mode = LLAMA_LOAD_MODE_NONE;   // 權重載入時會重排成快速格式；不用 mmap 才不會在記憶體裡放兩份
    m->model = llama_model_load_from_file(p, mp);
    env->ReleaseStringUTFChars(path, p);
    if (!m->model) { delete m; return 0; }
    auto cp = llama_context_default_params();
    cp.n_ctx = 1024;
    cp.n_batch = cp.n_ubatch = 512;
    cp.n_threads = cp.n_threads_batch = threads;
    m->ctx = llama_init_from_model(m->model, cp);
    if (!m->ctx) { delete m; return 0; }
    m->batch = llama_batch_ext_init(m->ctx);
    m->smpl = llama_sampler_chain_init(llama_sampler_chain_default_params());
    llama_sampler_chain_add(m->smpl, llama_sampler_init_greedy());
    return reinterpret_cast<jlong>(m);
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_tw_pigman_subs_Mt_run(JNIEnv * env, jobject, jlong h, jbyteArray prompt, jint maxNew) {
    auto * m = reinterpret_cast<MT *>(h);
    const auto * vocab = llama_model_get_vocab(m->model);
    std::string s(env->GetArrayLength(prompt), 0);
    env->GetByteArrayRegion(prompt, 0, (jsize) s.size(), reinterpret_cast<jbyte *>(&s[0]));
    std::vector<llama_token> t(s.size() + 8);
    int n = llama_tokenize(vocab, s.c_str(), (int) s.size(), t.data(), (int) t.size(), false, true);
    std::string out;
    if (n > 0 && n <= 512) {
        llama_memory_clear(llama_get_memory(m->ctx), true);
        if (feed(m, t.data(), n, 0)) {
            for (int i = 0; i < maxNew; i++) {
                llama_token id = llama_sampler_sample(m->smpl, m->ctx, -1);
                if (llama_vocab_is_eog(vocab, id)) break;
                char buf[256];
                int k = llama_token_to_piece(vocab, id, buf, sizeof buf, 0, false);
                if (k > 0) out.append(buf, k);
                if (!feed(m, &id, 1, n + i)) break;
            }
        }
    }
    jbyteArray r = env->NewByteArray((jsize) out.size());
    env->SetByteArrayRegion(r, 0, (jsize) out.size(), reinterpret_cast<const jbyte *>(out.data()));
    return r;
}

extern "C" JNIEXPORT void JNICALL
Java_tw_pigman_subs_Mt_free(JNIEnv *, jobject, jlong h) { delete reinterpret_cast<MT *>(h); }
