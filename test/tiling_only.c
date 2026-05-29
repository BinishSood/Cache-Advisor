#include <stdio.h>

#define N 1000

int A[N][N];
int B[N][N];
int C[N][N];

int main() {
    // Correct loop order but working set too large for L1
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            C[i][j] = A[i][j] + B[i][j];

    printf("%d\n", C[0][0]);
    return 0;
}
