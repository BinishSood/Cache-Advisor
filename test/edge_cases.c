#include <stdio.h>

#define N 300

int arr[N][N][N];
int arr2[N][N];
int arr3[N][N];

// Edge case 1: 3 nested loops with 3D array - correct order
void three_loops() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            for (int k = 0; k < N; k++)
                sum += arr[i][j][k];
    printf("three_loops: %d\n", sum);
}

// Edge case 2: constant index
void constant_index() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            sum += arr2[0][j];
    printf("constant_index: %d\n", sum);
}

// Edge case 3: single loop
void single_loop() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        sum += arr3[i][0];
    printf("single_loop: %d\n", sum);
}

// Edge case 4: bad loop order with 3 loops
void bad_three_loops() {
    int sum = 0;
    for (int i = 0; i < N; i++)
        for (int j = 0; j < N; j++)
            for (int k = 0; k < N; k++)
                sum += arr[k][j][i];
    printf("bad_three_loops: %d\n", sum);
}

int main() {
    three_loops();
    constant_index();
    single_loop();
    bad_three_loops();
    return 0;
}