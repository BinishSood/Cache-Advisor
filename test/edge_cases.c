#include <stdio.h>

#define N 300

int arr[N][N][N];  // 3D array
int arr2[N][N];
int arr3[N][N];

// Edge case 1: 3 nested loops with 3D array
void three_loops() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            for (int k = 0; k < N; k++)
                sum += arr[i][j][k];  // correct order - should not flag
}

// Edge case 2: constant index instead of variable
void constant_index() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            sum += arr2[0][j];  // constant in first index - should not flag
}

// Edge case 3: single loop with 2D array
void single_loop() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        sum += arr3[i][0];  // single loop - not enough info to flag
}

// Edge case 4: bad loop order with 3 loops
void bad_three_loops() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            for (int k = 0; k < N; k++)
                sum += arr[k][j][i];  // bad order
}

int main() {
    three_loops();
    constant_index();
    single_loop();
    bad_three_loops();
    return 0;
}