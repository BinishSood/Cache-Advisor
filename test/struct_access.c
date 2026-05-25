#include <stdio.h>
#include <stdlib.h>

#define N 100000

typedef struct {
    int id;
    char padding[256];  // large field making struct big
    int value;          // hot field, but far from id
} Item;

Item items[N];

int main() {
    // Initialize
    for (int i = 0; i < N; i++) {
        items[i].id = i;
        items[i].value = i * 2;
    }

    // Hot loop - only accessing 'value' but loading entire struct
    int sum = 0;
    for (int i = 0; i < N; i++)
        sum += items[i].value;

    printf("Sum: %d\n", sum);
    return 0;
}