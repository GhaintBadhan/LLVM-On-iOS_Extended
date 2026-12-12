#ifndef IOS_COMPILER_BENCHMARK_H
#define IOS_COMPILER_BENCHMARK_H
#include <stdio.h>
#include <time.h>
#include <stdint.h>
#include <sys/resource.h>

/* Invoke on a serial worker. Prepare resets output/cache state outside timing.
   Run waits for completion and verifies the result. Zero means success. */
typedef int (*BenchStep)(void *, unsigned);
static inline int measure_ios_compiler(FILE *csv, void *context,
                                      BenchStep prepare, BenchStep run) {
    if (!csv || !run || !prepare) return -1;
    if (fprintf(csv,"iteration,elapsed_ms,process_high_water_bytes\n") < 0) return -1;
    for (unsigned i = 0; i <= 7; ++i) {
        struct timespec a, b;
        struct rusage r;
        if (prepare(context, i) || clock_gettime(CLOCK_MONOTONIC, &a)) return -1;
        if (run(context, i)) return -1;
        if (clock_gettime(CLOCK_MONOTONIC, &b) || getrusage(RUSAGE_SELF, &r)) return -1;
        double ms = (b.tv_sec-a.tv_sec)*1000.0 + (b.tv_nsec-a.tv_nsec)/1000000.0;
        int64_t bytes = r.ru_maxrss;
#if defined(__linux__)
        bytes *= 1024;
#endif
        if (fprintf(csv,"%u,%.6f,%lld\n",i,ms,(long long)bytes) < 0 || fflush(csv)) return -1;
    }
    return 0;
}
#endif
