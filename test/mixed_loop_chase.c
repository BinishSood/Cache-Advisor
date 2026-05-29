#include <stdio.h>
#include <stdlib.h>

#define N 1000

typedef struct Node {
    int value;
    struct Node* next;
} Node;

Node* build_list(int n) {
    Node* head = NULL;
    Node* tail = NULL;
    for (int i = 0; i < n; i++) {
        Node* node = malloc(sizeof(Node));
        node->value = i;
        node->next = NULL;
        if (tail) tail->next = node;
        else head = node;
        tail = node;
    }
    return head;
}

int main() {
    // Build N separate single-node lists
    Node** lists = malloc(N * sizeof(Node*));
    for (int i = 0; i < N; i++) {
        lists[i] = build_list(1000);
    }

    int sum = 0;
    // Outer while iterates over lists array
    int idx = 0;
    Node* current = lists[0];

    // Mixed: while loop containing a for loop
    // The pointer chase (current = current->next) is inside the for loop
    // The for loop is inside the while loop
    while (idx < N) {
        current = lists[idx];
        for (int i = 0; i < 1000; i++) {
            if (current != NULL) {
                sum += current->value;
                current = current->next;  // pointer chase inside for loop
            }
        }
        idx++;
    }

    printf("Sum: %d\n", sum);
    return 0;
}
