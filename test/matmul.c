#include <stdio.h>

#define N 512

double A[N][N], B[N][N], C[N][N];

void matmul_naive(double A[N][N], double B[N][N], double C[N][N]) {
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            for (int k = 0; k < N; k++)
                C[i][j] += A[i][k] * B[k][j];
}

int main() {
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++) {
            A[i][j] = i + j;
            B[i][j] = i - j;
            C[i][j] = 0;
        }

    matmul_naive(A, B, C);
    printf("C[0][0] = %f\n", C[0][0]);
    return 0;
}